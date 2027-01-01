"""The Tessera map page layouts for the TESSND1 bench strip (AER-8180): the
shipped config/tessera/map.yaml rendered from the map keys as read off the
Beelink's bus during the session (live_keys.txt), at each ND and ORIENT
state the panel presses reached.  Run from a fix-gateway checkout with
pyserial on the path:

    PYTHONPATH=src python3 doc/evidence/aer-8180-tessnd1-bench/panel_layouts.py $D
"""

import os
import sys

from fixgw.plugins.tessera import protocol
from fixgw.plugins.tessera.page import Page

out = sys.argv[1]
here = os.path.dirname(os.path.abspath(__file__))
live = {}
for line in open(os.path.join(here, "live_keys.txt")):
    if line.startswith("@r"):
        key, value = line[2:].strip().split(";")[:2]
        live[key] = {"True": True, "False": False}.get(value, value)
        if isinstance(live[key], str):
            live[key] = float(value) if "." in value else int(value)
page = Page.load("src/fixgw/config/tessera/map.yaml")
states = {
    "panel_off": dict(MAPNDMODE=0, MAPORIENT=0),
    "panel_arc": dict(MAPNDMODE=1, MAPORIENT=0),
    "panel_ctr": dict(MAPNDMODE=2, MAPORIENT=0),
    "panel_nup_arc": dict(MAPNDMODE=1, MAPORIENT=1),
}
for name, state in states.items():
    v = dict(live, **state)
    read = lambda k: (v[k], False, False, False, False, False)  # noqa: E731
    tiles = page.render(read, page.initial_state())[0]
    with open("%s/%s.json" % (out, name), "w") as f:
        f.write(protocol.layout_payload(tiles))
