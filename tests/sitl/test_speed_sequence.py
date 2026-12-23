"""The speed sequence of the SITL harness (FGCSPD), flown on the stand-in
inner loop with its speed model: the half that needs no simulator. The CI job
flies the same sequence on ArduPlane SITL.
"""
from fixgw.plugins.guidance import computer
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
    assert "VS +800 at 15%: AP MIN SPEED, and the protection holding" in bad
