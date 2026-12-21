"""The monitor sequence on SITL with every FGCMON monitor removed from the
guidance computer: each planted step must fail."""
import sys
from fixgw.plugins.guidance import computer, monitor

monitor.Miscompare.check = lambda *a: None
monitor.Envelope.check = lambda *a: None
_v = computer.Guidance._verdicts
computer.Guidance._verdicts = lambda self: (False,) + _v(self)[1:]
_h = computer.Guidance._heartbeat


def beat(self):
    limit, self.limit = self.limit, False
    try:
        _h(self)
    finally:
        self.limit = limit


computer.Guidance._heartbeat = beat
from tests.sitl import run  # noqa: E402
sys.exit(run.main(sys.argv[1:]))
