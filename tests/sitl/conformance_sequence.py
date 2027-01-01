#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  ILMON2 (fix-gateway#821): the conformance suite as a sequence of the SITL
#  harness, so a provider behind a link runs the cases the gateway-hosted
#  ones run in the ordinary tests.
#
"""The inner-loop conformance suite (``tests/inner_loop_conformance.py``) on
a sequence bus.

``run(bus, out)`` runs the suite on whatever inner loop the bus has, and
writes ``<out>/report.md``: what the provider declares, each section's
outcome and every check with what was measured. The verdict is the suite's:
PASS when every section the provider owes passed, FAIL when one failed or
could not run on the bus, VOID when one's setup failed. A section it does not
owe is measured and reported as notes, never counted.
"""

import os

from tests.inner_loop_conformance import FAIL, NOTE, PASS, VOID, Suite, report
from tests.inner_loop_conformance import verdict as _verdict

STRIPS = True           # given the output directory, for the report


def run(bus, out=None):
    s = Suite(bus)
    results = s.run()
    if out is not None:
        with open(os.path.join(out, "report.md"), "w") as f:
            f.write(report(results, getattr(bus, "name", type(bus).__name__), s.offer,
                           s.mon_seen))
    return results


def verdict(results):
    return _verdict(results)


__all__ = ("FAIL", "NOTE", "PASS", "VOID", "run", "verdict")
