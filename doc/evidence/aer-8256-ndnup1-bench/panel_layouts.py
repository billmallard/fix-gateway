"""The Tessera map page layouts for the NDNUP1 bench strips (AER-8256): the
shipped config/tessera/map.yaml rendered from the map keys read off the
Beelink's bus (live_keys.txt), with MAPORIENT and MAPNDMODE as read back
after each press of the session (cycle.log), one layout per frame.  Run
from a fix-gateway checkout with pyserial on the path:

    PYTHONPATH=src python3 doc/evidence/aer-8256-ndnup1-bench/panel_layouts.py $D
"""

import os
import re
import sys

from fixgw.plugins.tessera import protocol
from fixgw.plugins.tessera.page import Page


def value(text):
    if text in ("True", "False"):
        return text == "True"
    return float(text) if "." in text else int(text)


out = sys.argv[1]
here = os.path.dirname(os.path.abspath(__file__))
live = {}
for line in open(os.path.join(here, "live_keys.txt")):
    key, text = line[2:].strip().split(";")[:2]
    live[key] = value(text)
page = Page.load("src/fixgw/config/tessera/map.yaml")
state = {}
for line in open(os.path.join(here, "cycle.log")):
    for key, text in re.findall(r"@r(MAPORIENT|MAPNDMODE);(\w+);", line):
        state[key] = value(text)
    frame = re.match(r"frame .*/(\w+)\.png$", line.strip())
    if frame:
        v = dict(live, **state)
        read = lambda k: (v[k], False, False, False, False, False)  # noqa: E731
        tiles = page.render(read, page.initial_state())[0]
        with open("%s/panel_%s.json" % (out, frame.group(1)), "w") as f:
            f.write(protocol.layout_payload(tiles))
        print(frame.group(1), state)
