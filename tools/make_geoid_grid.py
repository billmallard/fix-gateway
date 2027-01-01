#!/usr/bin/env python3
#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  Build fixgw.sim's geoid grid (VNAV4, fix-gateway#277) from GeographicLib's
#  EGM96 5-minute grid.
#
"""Write ``src/fixgw/sim/egm96_30min.z`` from GeographicLib's ``egm96-5.pgm``.

The source is NGA's EGM96 geoid (a US government work, public domain),
evaluated on a 5-minute grid and distributed by GeographicLib as
``geoids-distrib/egm96-5.tar.bz2`` (header "WGS84 EGM96, 5-minute grid",
2009-08-29; heights stored as ``offset + scale * n``, offset -108 m, scale
0.003 m). Every sixth node in each direction is kept, the 30-minute nodes,
unchanged but for rounding to the centimetre: no value here is interpolated.

Output: zlib of the rows from 90N to 90S (361), each from 0E eastward (720
nodes), as little-endian int16 centimetres, each row delta-coded along the
row (the first node as itself).

    curl -sL -o egm96-5.tar.bz2 \\
      https://sourceforge.net/projects/geographiclib/files/geoids-distrib/egm96-5.tar.bz2/download
    python3 -c "import tarfile; tarfile.open('egm96-5.tar.bz2').extractall('.')"
    python3 tools/make_geoid_grid.py geoids/egm96-5.pgm src/fixgw/sim/egm96_30min.z
"""

import array
import sys
import zlib

STEP = 6            # 5-minute nodes per 30-minute node
ROWS, COLS = 361, 720


def read_pgm(path):
    raw = open(path, "rb").read()
    offset = scale = None
    fields, pos = [], 0
    while len(fields) < 4:
        end = raw.index(b"\n", pos)
        line = raw[pos:end]
        pos = end + 1
        if line.startswith(b"# Offset "):
            offset = float(line.split()[2])
        elif line.startswith(b"# Scale "):
            scale = float(line.split()[2])
        elif not line.startswith(b"#"):
            fields += line.split()
    width, height = int(fields[1]), int(fields[2])
    data = array.array("H")
    data.frombytes(raw[pos:pos + 2 * width * height])
    if sys.byteorder == "little":
        data.byteswap()           # PGM 16-bit is big-endian
    return width, height, offset, scale, data


def main(src, out):
    width, height, offset, scale, data = read_pgm(src)
    if (width, height) != (4320, 2161) or offset is None or scale is None:
        raise SystemExit(f"{src}: not GeographicLib's egm96-5 grid ({width}x{height})")
    cells = array.array("h")
    for r in range(ROWS):
        prev = 0
        for c in range(COLS):
            n = data[(r * STEP) * width + c * STEP]
            cm = int(round((offset + scale * n) * 100.0))
            cells.append(cm - prev)
            prev = cm
    if sys.byteorder != "little":
        cells.byteswap()
    blob = zlib.compress(cells.tobytes(), 9)
    with open(out, "wb") as f:
        f.write(blob)
    print(f"{out}: {ROWS}x{COLS} nodes, {len(blob)} bytes")


if __name__ == "__main__":
    main(*sys.argv[1:3])
