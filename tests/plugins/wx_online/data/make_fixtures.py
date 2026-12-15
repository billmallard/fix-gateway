"""Cut the wx_online test fixtures from real responses (WXNET1).

Fetch the sources once, then run this from the repository root:

    mkdir -p /tmp/wx && cd /tmp/wx
    for f in metars tafs aircraftreports airsigmets; do
      curl -s -A fix-gateway-wx_online -O \
        https://aviationweather.gov/data/cache/$f.cache.xml.gz
    done
    curl -s -O https://mesonet.agron.iastate.edu/data/gis/images/4326/USCOMP/n0q_0.json
    curl -s -O https://mesonet.agron.iastate.edu/data/gis/images/4326/USCOMP/n0q_0.png
    cd - && python3 tests/plugins/wx_online/data/make_fixtures.py /tmp/wx

Each XML fixture keeps the response's header and a few of its records, so
the parser reads the real structure; the radar fixture is a crop of the real
image, written as an unfiltered PNG.
"""

import gzip
import os
import re
import shutil
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))

KEEP = {
    "metars": ("METAR", re.compile(
        r"<station_id>(KSWF|KGVW|CYKL|KORD|KATL|KDFW|PHNL|EGLL)</station_id>")),
    "tafs": ("TAF", re.compile(r"<station_id>(KJBR|KORD|KATL|EGLL)</station_id>")),
    "aircraftreports": ("AircraftReport", re.compile(
        r"<raw_text>(ARP LOT4TL|FAT UA|OKC UA|000 UBUS01 KMSC|[A-Z0-9]{3,4} UUA)")),
    "airsigmets": ("AIRSIGMET", re.compile(r"(<raw_text>)")),
}

# the radar crop: rows and columns of the 12200 x 5400 image (0.005 deg from
# 50N 126W), 30-32N 95-93W, where the image had storms
CROP = (3600, 4000, 6200, 6600)


def trim(name, src):
    tag, want = KEEP[name]
    text = gzip.open(os.path.join(src, name + ".cache.xml.gz")).read().decode()
    head, _, rest = text.partition("<%s>" % tag)
    records = re.findall(r"<%s>.*?</%s>" % (tag, tag), "<%s>" % tag + rest, re.S)
    kept = []
    seen = set()
    for r in records:
        m = want.search(r)
        if m and (tag in ("AIRSIGMET",) or m.group(1) not in seen):
            seen.add(m.group(1))
            kept.append(r)
    head = re.sub(r'num_results="\d+"', 'num_results="%d"' % len(kept), head)
    out = head + "".join(kept) + "</data></response>\n"
    with open(os.path.join(HERE, name + ".cache.xml.gz"), "wb") as f:
        f.write(gzip.compress(out.encode(), mtime=0))
    print(name, len(kept))


def png(pixels_rows, width, palette):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(
            ">I", zlib.crc32(kind + body))
    raw = b"".join(b"\x00" + row for row in pixels_rows)
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, len(pixels_rows), 8, 3, 0, 0, 0))
            + chunk(b"PLTE", palette)
            + chunk(b"IDAT", zlib.compress(raw, 9))
            + chunk(b"IEND", b""))


def crop(src):
    sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "..", "src"))
    from fixgw.plugins.wx_online import radar
    data = open(os.path.join(src, "n0q_0.png"), "rb").read()
    pixels = radar.decode_png(data)
    r0, r1, c0, c1 = CROP
    sub = pixels[r0:r1, c0:c1]
    out = png([bytes(row) for row in sub], c1 - c0, bytes(768))
    open(os.path.join(HERE, "n0q_crop.png"), "wb").write(out)
    shutil.copy(os.path.join(src, "n0q_0.json"), os.path.join(HERE, "n0q_0.json"))
    print("crop", sub.shape, int(sub.max()))


if __name__ == "__main__":
    for name in KEEP:
        trim(name, sys.argv[1])
    crop(sys.argv[1])
