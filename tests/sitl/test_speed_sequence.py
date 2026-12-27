"""The speed sequence of the SITL harness (FGCSPD), flown on the stand-in
inner loop with its speed model: the half that needs no simulator. The CI job
flies the same sequence on ArduPlane SITL.
"""
import copy

from fixgw.plugins.guidance import computer, monitor
from tests.sitl import run
from tests.sitl import speed_sequence as seq
from tests.sitl.standin_bus import StandInBus


def fly(out=None):
    bus = StandInBus()
    try:
        results = seq.run(bus, out)
    finally:
        bus.close()
    return results, bus


def failed(results):
    return [r["name"] for r in results if r["result"] in (seq.FAIL, seq.VOID)]


def test_the_speed_sequence_passes_on_the_stand_in(database, tmp_path):
    """Both recoveries hold the minimum speed, and each writes its strip."""
    results, bus = fly(str(tmp_path))
    assert seq.verdict(results) == seq.PASS, "\n".join(bus.lines)
    assert "ALT at idle: altitude given up, the held altitude kept" in [r["name"] for r in results]
    for name in ("vs", "alt"):
        rows = (tmp_path / ("speed_%s.csv" % name)).read_text().splitlines()
        assert len(rows) > 450 and rows[0].startswith("t,IAS,vmin")


def test_without_the_protection_the_recovery_fails(database, monkeypatch):
    """The bounds taken out of the guidance computer: the airplane slows
    through the minimum in VS, and the sequence says so."""
    monkeypatch.setattr(computer.Guidance, "_protect", lambda self, t, inp: t)
    results, _bus = fly()
    bad = failed(results)
    assert "VS +800 at 25%: AP MIN SPEED, and the protection holding" in bad


def test_a_disconnect_in_the_hold_fails_it(database, monkeypatch):
    """AP LIMIT on the way down hands the airplane to the inner loop's own
    mode, and the FMA stays as it was: the hold says the autopilot went."""
    monkeypatch.setattr(monitor, "ENVELOPE_PITCH_DEG", 0.5)
    results, bus = fly()
    off = [n for n in failed(results) if n.endswith("the autopilot engaged throughout")]
    assert off, "\n".join(bus.lines)
    gone = [r for r in results if r["name"] == off[0]][0]
    assert "AP LIMIT" in gone["APMSG"][0]


SITL_KNOWN = run.KNOWN_FAILURES[("speed", "sitl")]
DIP = "ALT at idle: IAS never more than 5 kt under the minimum for 45 s"
END = "ALT at idle: IAS within 3 kt of the minimum at the end"
MISTRACK = "ALT at idle: no AP MISTRACK"
OFF = "ALT at idle: the autopilot engaged throughout"


def sitl_outcome(results, failing):
    """The stand-in's checks, with those SITL fails failed."""
    out = copy.deepcopy(results)
    for r in out:
        if r["name"] in failing:
            r["result"] = seq.FAIL
    return out


def test_both_sitl_outcomes_of_the_idle_cut_are_known(database):
    """SITL's plane at idle, nose on ArduPlane's pitch limit, glides under its
    minimum. AP LIMIT disconnects it (most CI runs) or it stays coupled at 28 kt
    with an ALT mistrack (the 2026-12-26 dev runs): both read ``known``, and
    nothing else is excused."""
    results, _bus = fly()
    names = [r["name"] for r in results]
    for failing in ((DIP, OFF), (DIP, END, MISTRACK)):
        assert set(failing) <= set(names)
        marked = run.mark_known(sitl_outcome(results, failing), SITL_KNOWN, seq.FAIL)
        assert seq.verdict(marked) == seq.PASS
        assert sorted(r["name"] for r in marked if r["result"] == run.KNOWN) == sorted(failing)
    marked = run.mark_known(sitl_outcome(results, (DIP, "ALT at idle: the FMA still ALT")),
                            SITL_KNOWN, seq.FAIL)
    assert failed(marked) == ["ALT at idle: the FMA still ALT"]
