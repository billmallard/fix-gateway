"""The guidance computer's APCMD sequence of the SITL harness (FGCCI2), flown
on the stand-in inner loop: the half of the swappability test of
doc/flight_guidance.md 3.5 that needs no simulator. The CI job flies the same
sequence on ArduPlane SITL.
"""
import pytest

from fixgw.plugins.guidance import computer, laws
from tests.sitl import guidance_sequence as seq
from tests.sitl.standin_bus import StandInBus
from tests.standin_inner_loop import StandIn


def fly(standin=StandIn):
    bus = StandInBus(standin=standin, guidance=True)
    try:
        results = seq.run(bus)
    finally:
        bus.close()
    return results, bus


def failed(results):
    return [r["name"] for r in results if r["result"] in (seq.FAIL, seq.VOID)]


def test_the_sequence_passes_on_the_stand_in(database):
    """Every check passes on the stand-in, each inside its time limit, and
    every segment of the brief's sequence is in it."""
    results, bus = fly()
    assert seq.verdict(results) == seq.PASS, "\n".join(bus.lines)
    names = [r["name"] for r in results]
    for step in ("AP: engaged in ROL and VS", "HDG +90: APLAT HDG",
                 "HDG -120: holds the heading within 5 deg for 10 s",
                 "VS +500 to ALTSEL: captured: ALT at ALTSEL",
                 "VS +500 to ALTSEL: overshoot within 50 ft",
                 "ALT in a descent: APVERT ALT",
                 "LVL from a bank: level on both axes in 30 s",
                 "DISC: the pilot's, said on APDISC"):
        assert step in names
    assert sum(n.endswith("no mistrack said") for n in names) == 6


def test_a_capture_that_never_rounds_off_fails(database, monkeypatch):
    """The planted capture-law fault: the capture commands the selected rate
    all the way to ALTSEL, with no h / tau. On the stand-in the airplane still
    stops at ALTSEL (the target's limit), so only the law's own check fails."""
    monkeypatch.setattr(laws, "capture_rate",
                        lambda h, rate, tau: (1 if h > 0 else -1) * abs(rate) if h else 0)
    results, _bus = fly()
    assert seq.verdict(results) == seq.FAIL
    assert failed(results) == ["VS +500 to ALTSEL: the commanded rate rounds off below 400 fpm"]


def test_a_capture_that_never_starts_fails(database, monkeypatch):
    """A second capture fault: the capture never starts. The sequence stops
    there and says so; it does not fly on into ALT and LVL."""
    monkeypatch.setattr(laws, "capture_starts", lambda h, rate, tau: False)
    results, _bus = fly()
    bad = failed(results)
    assert bad[0].startswith("VS +500 to ALTSEL: the capture starts ")
    assert not any(n.startswith(("ALT in a descent", "LVL")) for n in bad)


def test_a_capture_that_starts_late_fails(database, monkeypatch):
    """tau a tenth of the brief's: the capture starts 10 ft out, and the
    rate falls short of VSSEL before it, which the guidance computer itself
    says is a mistrack."""
    real = laws.capture_starts
    monkeypatch.setattr(laws, "capture_starts", lambda h, rate, tau: real(h, rate, tau / 10.0))
    results, _bus = fly()
    bad = failed(results)
    assert any(n.startswith("VS +500 to ALTSEL: the capture starts ") for n in bad)
    assert "VS +500 to ALTSEL: no mistrack said" in bad


def test_a_mode_shown_before_the_inner_loop_takes_it_fails(database, monkeypatch):
    """Section 7.1: a guidance computer that shows the mode asked for, not the
    mode taken. Every verification passes at once; the watch catches it on an
    inner loop slower than that."""
    class Slow(StandIn):
        """Takes each new vertical target 3 s late."""

        def _act(self, request):
            target = getattr(request, "target", None)
            if target is not None and not target.lateral and (
                    self.vert is None or target.verb != self.vert.verb):
                self.late = getattr(self, "late", [])
                self.late.append((self.t + 3.0, request))
                return
            super()._act(request)

        def step(self, dt):
            for at, request in list(getattr(self, "late", [])):
                if self.t >= at:
                    self.late.remove((at, request))
                    super()._act(request)
            super().step(dt)

    real = computer.Guidance._echoed
    monkeypatch.setattr(computer.Guidance, "_echoed", lambda self, *a, **k: True)
    results, _bus = fly(Slow)
    monkeypatch.setattr(computer.Guidance, "_echoed", real)
    assert "the mode shown was the mode taken: vert" in failed(results)


class TraceBus:
    """The bus of fix-gateway#651's failed SITL run (51202350819, attempt 1)
    at the AP press, replayed: VS 244 at the press at 113.7 s, still climbing
    to 409 by APENG at 114.2 s. The guidance computer syncs ``VSSEL`` at the
    press, and APENG comes 0.5 s later, as the log has it."""

    ENGAGE_S = 0.5

    def __init__(self, vssel):
        self.t, self.pressed, self.vssel = 113.7, None, vssel
        self.keys = dict(HEAD=72.5, ALT=1301.0, APENG=False, ILENG=False, APLAT="",
                         APVERT="", APVERTARM="", FDENG=False, APCMD="", APMSG="",
                         ILMSG="", VSSEL=None)

    def vs(self):
        since = 0.0 if self.pressed is None else self.t - self.pressed
        return min(244.0 + (409.0 - 244.0) * since / self.ENGAGE_S, 409.0)

    def read(self, key):
        if key == "VS":
            return self.vs()
        if self.pressed is not None and self.t - self.pressed >= self.ENGAGE_S - 1e-9:
            self.keys.update(APENG=True, ILENG=True, APLAT="ROL", APVERT="VS",
                             APVERTARM="ALT", FDENG=True)
        return self.keys.get(key)

    def write(self, key, value):
        self.keys[key] = value
        if key == "APCMD" and value.endswith(" AP"):
            self.pressed = self.t
            self.keys["VSSEL"] = self.vssel

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds

    def say(self, text):
        pass


def sync_check(vssel):
    sequence = seq.Sequence(TraceBus(vssel))
    assert sequence.engage()
    return next(r for r in sequence.results if r["name"].startswith("AP: VSSEL synced"))


def test_vssel_synced_at_the_press_passes_while_vs_still_climbs():
    """SITLVS1: VSSEL 200 synced from VS 244 at the press passes, though VS
    reads 409 by APENG. Judged against the one reading at APENG it failed
    on #651, #668 and #673."""
    check = sync_check(200)
    assert check["result"] == seq.PASS, check
    assert check["VS"] == pytest.approx(409.0)


@pytest.mark.parametrize("vssel", [700, 0, 250, None])
def test_vssel_not_synced_to_the_rate_still_fails(vssel):
    """VSSEL far from every VS from the press to APENG (244 to 409), or not
    to 100 fpm, or never written, still fails."""
    assert sync_check(vssel)["result"] == seq.FAIL


@pytest.mark.parametrize("caps", [("HDG", "ALT", "VS"), ()])
def test_an_inner_loop_that_offers_too_little_is_void_not_failed(database, caps):
    """No TRK, or nothing: the guidance computer offers no AP, so nothing was
    flown and nothing passed or failed."""
    class Short(StandIn):
        CAPS = caps

    results, _bus = fly(Short)
    assert seq.verdict(results) == seq.VOID
    assert [r["name"] for r in results] == ["setup"]
