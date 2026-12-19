"""The layouts of the NAV page's XPDR view (XPDR2) for the firmware's renderer.

Run from a fix-gateway checkout: PYTHONPATH=src python3 <this> OUTDIR.  It
writes one layout JSON per state below, drawn through the shipped
config/tessera/nav.yaml as the plugin draws it, and a manifest line for each
(README.md, "The transponder view").
"""

import json
import os
import sys

from fixgw.plugins.tessera import protocol
from fixgw.plugins.tessera.page import Page

PAGE = "src/fixgw/config/tessera/nav.yaml"
NAV = dict(NAV1FREQ=113.8, NAV1STDFREQ=114.9, NAV1ID="GVO",
           NAV2FREQ=110.3, NAV2STDFREQ=108.0, NAV2ID="IGVO")
REPORT = dict(XPDRCODE=1200, XPDRMODE=3, XPDRREPLY=True, XPDRIDENT=False,
              XPDRSPECIAL=0, XPDRCMD="")


def layout(view, digits="", sent=None, stale=(), **changes):
    page = Page.load(PAGE)
    values = dict(NAV, **REPORT)
    values.update(changes)

    def read(key):
        return (values[key], False, key in stale, False, False, False)

    state = page.initial_state()
    state.view = view
    state.entry, state.entry_at = digits, 0.0 if digits else None
    state.sent, state.sent_at = sent, 0.0 if sent else None
    return protocol.layout_payload(page.buttons(read, state))


# (file, what it shows): in sheet order, left to right, top to bottom.
SCREENS = [
    ("xpdr_nav", layout("NAV")),
    ("xpdr_rest", layout("XPDR")),
    ("xpdr_entering", layout("XPDR", digits="45")),
    ("xpdr_sent", layout("XPDR", sent="4521")),
    ("xpdr_emerg", layout("XPDR", XPDRCODE=7700, XPDRSPECIAL=3, XPDRIDENT=True)),
    ("xpdr_reserved", layout("XPDR", XPDRCODE=7777, XPDRSPECIAL=4, XPDRMODE=1,
                             XPDRREPLY=False)),
    ("xpdr_gnd", layout("XPDR", XPDRMODE=4)),
    ("xpdr_stale", layout("XPDR", stale=tuple(REPORT))),
]


def main(out):
    os.makedirs(out, exist_ok=True)
    # Paths relative to OUTDIR: run the renderer from there.
    lines = ["rail\trail_nav.json"]
    rail = protocol.rail_line(
        [("MAP", "lc:e110"), ("AUTOPILOT", "lc:e1de"), ("FPL", "lc:e53e"),
         ("COM", "lc:e142"), ("NAV", "lc:e09b"), ("AUDIO", "lc:e0f1")]
    )[len("AD_RAIL "):]
    with open(os.path.join(out, "rail_nav.json"), "w") as f:
        f.write(rail)
    for name, payload in SCREENS:
        json.loads(payload)  # well formed
        with open(os.path.join(out, name + ".json"), "w") as f:
            f.write(payload)
        lines.append("screen\tout/%s.ppm\t%s.json\tFIXGW\tNAV\t0" % (name, name))
    with open(os.path.join(out, "xpdr.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
