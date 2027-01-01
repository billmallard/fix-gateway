#!/usr/bin/env python3
"""ILMON2: the conformance report for each gateway-hosted provider.

    CC=cc PYTHONPATH=.:src python3 doc/evidence/ilmon2/report.py [OUT_DIR]

from the repository root. Runs the conformance suite
(``tests/inner_loop_conformance.py``) on each rig of
``tests/conformance_rigs.py``, each on a freshly loaded database, and writes
``<OUT_DIR>/<provider>.md`` (default ``doc/evidence/ilmon2``). The box's C
core is built with ``CC``, as in ``tests/ilbox``. The MAVLink role's report
comes from the CI job's SITL run (``python -m tests.sitl.run --sequence
conformance --inner-loop sitl``), not from here.
"""

import importlib
import os
import sys
import time

import fixgw.database as fixdb
from tests import conformance_rigs as rigs
from tests import inner_loop_conformance as suite
from tests.standin_inner_loop import StandIn

RIGS = (
    ("standin_attitude", "The stand-in at attitude level", lambda: rigs.StandInRig()),
    ("standin_target", "The stand-in at target level", lambda: rigs.StandInRig(standin=StandIn)),
    ("xplane_inner", "X-Plane's provider (xplane_inner)", rigs.XplaneRig),
    ("ilbox", "The box (ilbox), behind its netfix parent", rigs.BoxRig),
)


def main(out):
    os.makedirs(out, exist_ok=True)
    worst = 0
    for key, title, make in RIGS:
        importlib.reload(fixdb)
        fixdb.init("src/fixgw/config/database.yaml")
        start = time.monotonic()
        rig = make()
        offer, mon = rig.read("ILCAPS"), rig.read("ILMON")
        try:
            results = suite.run(rig)
        finally:
            rig.close()
        verdict = suite.verdict(results)
        with open(os.path.join(out, key + ".md"), "w") as f:
            f.write(suite.report(results, title, offer, mon))
        print("%s: %s, %d checks, %.0f s" % (key, verdict.upper(), len(results),
                                             time.monotonic() - start), flush=True)
        worst = max(worst, 0 if verdict == suite.PASS else 1)
    return worst


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "doc/evidence/ilmon2"))
