"""The layouts for map_layers.png and rail_map.png (TESS9, AER-7530): the
shipped config/tessera/map.yaml in two states, and the rail the shipped
connection sends.  Run from a fix-gateway checkout with pyserial on the path:

    PYTHONPATH=src python3 doc/plugins/images/tessera/map_layouts.py $D
"""

import sys

import yaml

from fixgw.plugins.tessera import protocol
from fixgw.plugins.tessera.page import Page

out = sys.argv[1]
page = Page.load("src/fixgw/config/tessera/map.yaml")
# Each layer key's initial, pyEfis's default (doc/map_keys.md).
base = dict(MAPRANGE=10.0, MAPSTYLE=0, MAPRADAR=False, MAPMETAR=False,
            MAPAIRPORTS=True, MAPFIXES=False, MAPNAVAIDS=True,
            MAPAIRWAYS=False, MAPROADS=True, MAPRIVERS=True, MAPTRAFFIC=True,
            MAPAIRSPACE=True, MAPORIENT=0, MAPNDMODE=0)
states = {
    "map_layers_default": {},
    "map_layers_wx": dict(MAPSTYLE=1, MAPRADAR=True, MAPMETAR=True,
                          MAPFIXES=True, MAPAIRWAYS=True, MAPROADS=False,
                          MAPRIVERS=False, MAPTRAFFIC=False,
                          MAPAIRSPACE=False, MAPORIENT=1,
                          MAPNDMODE=1),
}
for name, state in states.items():
    v = dict(base, **state)
    read = lambda k: (v[k], False, False, False, False, False)  # noqa: E731
    tiles = page.render(read, page.initial_state())[0]
    with open("%s/%s.json" % (out, name), "w") as f:
        f.write(protocol.layout_payload(tiles))
pages = yaml.safe_load(open("src/fixgw/config/connections/tessera.yaml"))
rail = [(Page.load("src/fixgw/config/" + e["file"]).name, e["icon"])
        for e in pages["tessera"]["pages"][1:]]
with open("%s/rail_pages.json" % out, "w") as f:
    f.write(protocol.rail_line(rail)[len("AD_RAIL "):])
