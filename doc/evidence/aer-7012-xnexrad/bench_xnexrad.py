"""Cost of the netfix NEXRAD box request on the worst-case mosaic (AER-7012).
Run from a fix-gateway checkout:

    PYTHONPATH=src python3 doc/evidence/aer-7012-xnexrad/bench_xnexrad.py \
        tests/plugins/stratux/data/fisb-decode-tg30-2020.978.gz

It builds the AER-5937 worst case (doc/evidence/aer-5937-nexrad-pi5/): every
CONUS (scale 1) and every regional (scale 0) position from 20N to 55N and 130W
to 60W, each a real run-length block from tg30 re-addressed there, 48,090
blocks.  Then, for boxes from a terminal area to the whole of it, it times
what the netfix server does per request, nexrad.box_reply() and json.dumps(),
and reports the blocks found, the blocks sent and the reply's size.
"""
import gzip
import json
import platform
import sys
import time

from fixgw.plugins.stratux import fisb, nexrad

BOXES = [
    ("1 x 1 deg (terminal)", (37.5, -121.5, 38.5, -120.5)),
    ("3 x 3 deg", (36.5, -122.5, 39.5, -119.5)),
    ("6 x 8 deg", (35.0, -124.0, 41.0, -116.0)),
    ("whole worst case", (20.0, -130.0, 55.0, -60.0)),
]


def best_of(n, fn):
    out = []
    result = None
    for _ in range(n):
        t = time.perf_counter()
        result = fn()
        out.append(time.perf_counter() - t)
    return min(out), result


def main(path):
    with gzip.open(path, "rt") as f:
        lines = [ln.strip() for ln in f if ln.startswith("+")]
    frames = [(bytes.fromhex(ln[1:].split(";")[0]), float(ln.rsplit("t=", 1)[1].rstrip(";")))
              for ln in lines]
    print("host", platform.node(), platform.machine(), "python", platform.python_version())

    payloads = {63: [], 64: []}
    for data, _rx in frames:
        for a in fisb.parse_uat_uplink(data).apdus:
            if a.product_id in payloads and a.payload[0] & 0x80:
                payloads[a.product_id].append(a.payload)

    def readdress(payload, number):
        return bytes([(payload[0] & 0xF0) | (number >> 16), (number >> 8) & 0xFF,
                      number & 0xFF]) + payload[3:]

    def positions(scale):
        step = nexrad.SCALES[scale]
        out = []
        for row in range(20 * 15, 55 * 15, step):  # 4' rows
            for lon in range(-130 * 60, -60 * 60, 48 * step):
                col = (lon + 360 * 60) // 48
                out.append(row * 450 + col + (step - 1) * 450)  # north-west cell
        return out

    now = frames[-1][1]
    hour, minute = time.gmtime(now)[3:5]
    m = nexrad.Mosaic()
    for pid, scale in ((64, 1), (63, 0)):
        src = payloads[pid]
        apdus = [fisb.Apdu(pid, 0, None, None, hour, minute, False, None, None, None,
                           readdress(src[i % len(src)], n))
                 for i, n in enumerate(positions(scale))]
        for i in range(0, len(apdus), 20):
            m.ingest(fisb.Uplink(0.0, 0.0, True, 1, apdus[i:i + 20]), now)
    print("mosaic: %d blocks, %s" % (len(m.cells), m.product_counts()))

    nexrad.register(m)
    try:
        for name, box in BOXES:
            t_reply, reply = best_of(5, lambda: nexrad.box_reply(box, now))
            t_json, line = best_of(5, lambda: json.dumps(reply, separators=(",", ":")))
            print("%-22s total %6d  sent %5d  truncated %-5s  reply %8.1f kB  "
                  "box_reply %6.1f ms  json %6.1f ms" % (
                      name, reply["total"], len(reply["blocks"]), reply["truncated"],
                      len(line) / 1000.0, t_reply * 1000, t_json * 1000))
    finally:
        nexrad.unregister(m)


if __name__ == "__main__":
    main(sys.argv[1])
