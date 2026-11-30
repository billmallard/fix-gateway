"""The FPL page's two sample states for doc/plugins/images/tessera (TESS7).
Run from a fix-gateway checkout: PYTHONPATH=src python3 fpl_layouts.py OUTDIR"""
import sys

from fixgw.plugins.tessera import protocol
from fixgw.plugins.tessera.fplpage import FplPage

out = sys.argv[1]
v = dict(FPLCOUNT=6, FPLSEQ=1, FPLLDSEQ=1, FPLSTATE=1, FPLACTLEG=2, FPLPHASE="ENR",
         WPFROM="KAAA", WPNEXT="BRAVO", WPDIS=24.6, WPETE=738, FPLSEGCNT=4,
         FPLHOLDSLOT=3, FPLHOLDENT="TEARDROP", FPL3PT="HM")
for n, (ident, flags) in enumerate([("KAAA", 0), ("ALPHA", 0), ("BRAVO", 0),
                                    ("CHARL", 2), ("DELTA", 4), ("ECHO", 8)], 1):
    v["FPL%dID" % n], v["FPL%dFLAGS" % n] = ident, flags
for k, (kind, first) in enumerate([(0, 1), (0, 2), (0, 3), (4, 4)], 1):
    v["FPLS%dKIND" % k], v["FPLS%dFIRST" % k] = kind, first


def read(key):
    return (v.get(key, 0), False, False, False, False, False)


# The TO waypoint is ALPHA; the knob has moved the highlight two slots on, to
# CHARL; the last command (a direct-to BRAVO, seq 17) was accepted.
page = FplPage({"kind": "flightplan"})
page.sent(17, "DTO", 3)
page.answer(17, True, "")
page.knob(2, read)
open(out + "/fpl_page.json", "w").write(protocol.layout_payload(page.buttons(read)))
# The same, after the engine refused an ACT (seq 18) for want of a position.
page.sent(18, "ACT", 4)
page.answer(18, False, "NO POSITION")
open(out + "/fpl_refused.json", "w").write(protocol.layout_payload(page.buttons(read)))
open(out + "/rail_fpl.json", "w").write(
    protocol.rail_line([("MAP", "lc:e110"), ("FPL", "lc:e53e")])[len("AD_RAIL "):])
