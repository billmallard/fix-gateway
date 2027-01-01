"""The layouts of the XPDR page (XPDR2) for the firmware's renderer.

Run from a fix-gateway checkout: PYTHONPATH=src python3 <this> OUTDIR.  It
writes one layout JSON per state below, drawn through the shipped
config/tessera/xpdr.yaml as the plugin draws it, the rail, and a manifest
(README.md, "The XPDR page").
"""

import json
import os
import sys

from fixgw.plugins.tessera import protocol
from fixgw.plugins.tessera.page import Page

PAGE = "src/fixgw/config/tessera/xpdr.yaml"
REPORT = dict(XPDRCODE=1200, XPDRMODE=3, XPDRREPLY=True, XPDRIDENT=False,
              XPDRSPECIAL=0, XPDRCMD="")


def layout(digits="", sent=None, stale=(), failed=(), **changes):
    page = Page.load(PAGE)
    values = dict(REPORT, **changes)

    def read(key):
        return (values[key], False, key in stale, False, key in failed, False)

    state = page.initial_state()
    state.entry, state.entry_at = digits, 0.0 if digits else None
    state.sent, state.sent_at = sent, 0.0 if sent else None
    return protocol.layout_payload(page.buttons(read, state))


# (file, what it shows): in sheet order, left to right, top to bottom, four
# to a sheet.
REPORTED = ("XPDRCODE", "XPDRMODE", "XPDRREPLY", "XPDRIDENT", "XPDRSPECIAL")
SCREENS = [
    ("xpdr_rest", layout()),
    ("xpdr_entering", layout(digits="45")),
    ("xpdr_sent", layout(sent="4521")),
    ("xpdr_emerg", layout(XPDRCODE=7700, XPDRSPECIAL=3, XPDRIDENT=True)),
    ("xpdr_reserved", layout(XPDRCODE=7777, XPDRSPECIAL=4, XPDRMODE=1,
                             XPDRREPLY=False)),
    ("xpdr_gnd", layout(XPDRMODE=4)),
    ("xpdr_failed", layout(failed=REPORTED)),
    ("xpdr_stale", layout(stale=REPORTED)),
]


def main(out):
    os.makedirs(out, exist_ok=True)
    # Paths relative to OUTDIR: run the renderer from there.
    lines = ["rail\trail_xpdr.json"]
    rail = protocol.rail_line(
        [("MAP", "lc:e110"), ("AUTOPILOT", "lc:e1de"), ("FPL", "lc:e53e"),
         ("COM", "lc:e142"), ("NAV", "lc:e09b"), ("AUDIO", "lc:e0f1")]
    )[len("AD_RAIL "):]
    with open(os.path.join(out, "rail_xpdr.json"), "w") as f:
        f.write(rail)
    for name, payload in SCREENS:
        json.loads(payload)  # well formed
        with open(os.path.join(out, name + ".json"), "w") as f:
            f.write(payload)
        lines.append("screen\tout/%s.ppm\t%s.json\tFIXGW\tXPDR\t0" % (name, name))
    with open(os.path.join(out, "xpdr.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main(sys.argv[1])
