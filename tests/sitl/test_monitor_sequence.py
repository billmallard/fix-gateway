"""The monitor sequence of the SITL harness (FGCMON), flown on the stand-in
inner loop: the half that needs no simulator. The CI job flies the same
sequence on ArduPlane SITL.
"""
import pytest

from fixgw.plugins.guidance import computer, monitor
from tests.sitl import monitor_sequence as seq
from tests.sitl.standin_bus import StandInBus


def fly():
    bus = StandInBus()
    try:
        results = seq.run(bus)
    finally:
        bus.close()
    return results, bus


def failed(results):
    return [r["name"] for r in results if r["result"] in (seq.FAIL, seq.VOID)]


def test_the_monitor_sequence_passes_on_the_stand_in(database):
    """Each planted fault raises its verdict, and nothing else is raised."""
    results, bus = fly()
    assert seq.verdict(results) == seq.PASS, "\n".join(bus.lines)
    names = [r["name"] for r in results]
    assert "AP LIMIT: the inner loop released" in names
    assert "AP LIMIT: the heartbeat stopped" in names


@pytest.mark.parametrize("removed,fails", [
    ("miscompare", "AP MISCOMPARE: EFIS bank +8 deg raises it"),
    ("mistrack", "AP MISTRACK: EFIS VS +900 fpm raises it"),
    ("envelope", "AP LIMIT: EFIS bank +45 deg raises it"),
    ("heartbeat", "AP LIMIT: the heartbeat stopped"),
])
def test_each_monitor_removed_fails_its_step(database, monkeypatch, removed, fails):
    """With one monitor taken out of the guidance computer, the step that
    plants its fault fails."""
    if removed == "miscompare":
        monkeypatch.setattr(monitor.Miscompare, "check", lambda *a: None)
    elif removed == "mistrack":
        monkeypatch.setattr(computer.Guidance, "_verdicts", _no_mistrack)
    elif removed == "envelope":
        monkeypatch.setattr(monitor.Envelope, "check", lambda *a: None)
    else:
        monkeypatch.setattr(computer.Guidance, "_heartbeat", _always_beat)
    results, _bus = fly()
    assert fails in failed(results)


_verdicts = computer.Guidance._verdicts
_heartbeat = computer.Guidance._heartbeat


def _no_mistrack(self):
    return (False,) + _verdicts(self)[1:]


def _always_beat(self):
    limit, self.limit = self.limit, False
    try:
        _heartbeat(self)
    finally:
        self.limit = limit
