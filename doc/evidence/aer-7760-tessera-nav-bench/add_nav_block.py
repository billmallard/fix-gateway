"""AER-7591 bench session (reused by AER-7760): write <dst> as <src> with fix-gateway's shipped
NAVR1 `nav:` block (connections/xplane.yaml) added after the `com:` block,
so the bench's X-Plane plugin reports and tunes NAV1/NAV2.  A file that
already has a `nav:` block is copied unchanged.  python3 add_nav_block.py SRC DST"""
import sys

NAV = ["    nav:\n", "        enabled: true\n", "        radios: [1, 2]\n",
       "        frequency_scale: 10.0\n"]
src, dst = sys.argv[1], sys.argv[2]
lines = open(src).readlines()
if not any(l.rstrip() == "    nav:" for l in lines):
    i = next(k for k, l in enumerate(lines) if l.rstrip() == "    com:")
    i += 1
    while i < len(lines) and lines[i].startswith("        "):
        i += 1
    lines[i:i] = ["\n"] + NAV
open(dst, "w").writelines(lines)
