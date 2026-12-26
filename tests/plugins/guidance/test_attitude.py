"""The guidance computer over an inner loop that offers ``ATT`` (ATTX1; Bill,
2026-12-26: the seam moves to pitch and bank; doc/flight_guidance.md
section 3.6).

The stand-in here flies the pitch and bank it is sent, with a lag, as
X-Plane's servos do (XPB-034), and does nothing with the targets but echo
them. So a mode test passes only if the guidance computer's own laws fly the
airplane where the mode says.
"""

import math

import pytest

from fixgw import inner_loop
from tests.plugins.guidance.test_guidance import Flight
from tests.standin_inner_loop import FT_TO_M, G_MPS2, KT_TO_MPS, StandIn


class AttitudeFlown(StandIn):
    """Flies ``ATT``. Its flight path is its pitch: no angle of attack."""

    CAPS = ("HDG", "TRK", "ALT", "VS", "ATT")
    hand = True             # the sensors read its pitch engaged or not
    TAU = 1.2               # s, the attitude's lag behind the command

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.att = self.att_at = None
        self.att_cmd = (0.0, 0.0)

    def _act(self, request):
        if getattr(request, "verb", None) == "ATT":
            if self.engaged:
                self.att, self.att_at = request.target.values, self.t
            return
        super()._act(request)
        if getattr(request, "verb", None) in ("ENG", "DISENG"):
            self.att = self.att_at = None

    def step(self, dt):
        if self.engaged and self.att_at is not None \
                and self.t - self.att_at > inner_loop.ATT_LOSS_S:
            self.takeover("Commands stopped")
        super().step(dt)

    def _fly(self, dt):
        v = max(self.tas_kt * KT_TO_MPS, 1.0)
        pitch, bank = self.att if self.att is not None else (self.pitch_cmd, self.bank)
        self.att_cmd = (pitch, bank)
        k = min(1.0, dt / self.TAU)
        self.bank += (bank - self.bank) * k
        self.heading = (self.heading + math.degrees(
            G_MPS2 * math.tan(math.radians(self.bank)) / v) * dt) % 360.0
        self.pitch_cmd += (pitch - self.pitch_cmd) * k      # the model's pitch
        self.vs_fpm = v * math.tan(math.radians(self.pitch_cmd)) / FT_TO_M * 60.0
        self.alt_ft += self.vs_fpm / 60.0 * dt

    def publish(self):
        super().publish()
        if self.enabled and self.engaged:
            self.parent.db_write("ILPITCH", round(self.att_cmd[0], 2))
            self.parent.db_write("ILROLL", round(self.att_cmd[1], 2))


@pytest.fixture
def flight(database):
    def make(**kw):
        kw.setdefault("standin", AttitudeFlown)
        return Flight(database, **kw)
    return make


def att_lines(f):
    return [line for line in f.lines if line.split()[1:2] == ["ATT"]]


def test_att_goes_every_cycle_to_an_inner_loop_that_offers_it(flight):
    f = flight()
    f.engage()
    n = len(att_lines(f))
    f.step(2.0)
    assert 19 <= len(att_lines(f)) - n <= 21


def test_att_never_goes_to_an_inner_loop_that_does_not_offer_it(flight):
    f = flight(standin=StandIn)
    f.engage()
    f.step(2.0)
    assert att_lines(f) == []


def test_the_targets_still_go_and_the_mode_shown_is_the_mode_taken(flight):
    f = flight(vs=480.0)
    f.set("ALTSEL", 8500)
    f.engage()
    assert f.state() == (True, "ROL", "VS")
    assert f.il.lat.verb == "TRK" and f.il.vert.values == (500, 8500)
    assert f.r("APCAPS") == "AP,FD,LVL,HDG,NAV,VS,ALT,DISC"


def test_vs_flies_the_selected_rate_on_our_own_law(flight):
    f = flight()
    f.engage()
    f.set("VSSEL", -500)
    f.until(lambda: abs(f.il.vs_fpm + 500) < 50, 15.0, "-500 fpm")
    worst = 0.0
    for _ in range(300):
        f.step()
        worst = max(worst, abs(f.il.vs_fpm + 500))
    assert worst < 75
    assert f.state() == (True, "ROL", "VS")
    assert f.r("APMISTRK") is False


def test_a_climb_captures_altsel_and_holds_it(flight):
    f = flight(alt=5000.0)
    f.engage()
    f.set("ALTSEL", 5400)
    f.set("VSSEL", 500)
    f.until(lambda: f.r("APVERT") == "ALT", 120.0, "captured")
    top = f.il.alt_ft
    for _ in range(300):
        f.step()
        top = max(top, f.il.alt_ft)
    assert top - 5400 < 40
    assert abs(f.il.alt_ft - 5400) < 30
    assert f.r("APALTREF") == 5400


def test_hdg_turns_to_the_bug_inside_the_bank_limit(flight):
    f = flight(heading=0.0)
    f.engage()
    f.set("HEADBUG", 90)
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 3.0, "HDG taken")
    most = 0.0

    def there():
        nonlocal most
        most = max(most, abs(f.il.bank))
        return abs(f.il.heading - 90.0) < 2.0 and abs(f.il.bank) < 2.0
    f.until(there, 90.0, "on the bug")
    assert most <= 25.5
    assert f.r("APMISTRK") is False


def test_alt_holds_the_altitude_at_the_press(flight):
    f = flight(alt=6200.0, vs=300.0)
    f.engage()
    f.step(3.0)
    f.press("ALT")
    f.until(lambda: f.r("APVERT") == "ALT", 3.0, "ALT taken")
    ref = f.r("APALTREF")
    f.step(40.0)
    assert abs(f.il.alt_ft - ref) < 30


def test_the_bars_are_the_command_the_inner_loop_flies(flight):
    f = flight()
    f.engage()
    f.set("VSSEL", 400)
    f.step(5.0)
    line = att_lines(f)[-1].split()
    assert abs(f.r("FDPITCH") - float(line[2])) < 0.5
    assert abs(f.r("FDROLL") - float(line[3])) < 0.5


def test_no_command_lets_the_inner_loop_go_and_that_is_an_automatic_disconnect(flight, database):
    f = flight()
    f.engage()
    f.sensors = False               # the EFIS's sensors stop: no law, no ATT
    for key in ("ROLL", "PITCH", "TRACK", "ALT", "VS", "TAS"):
        database.get_raw_item(key).fail = True
    f.step(inner_loop.ATT_LOSS_S + 0.6)
    assert f.il.engaged is False
    assert f.r("APENG") is False
    assert f.r("APDISC") is True and f.r("APDISCSRC") == "AUTO"
    assert f.r("APMSG") == "Commands stopped"


def test_a_simulators_inner_loop_needs_no_independent_monitor(flight, database):
    """X-Plane is the airplane, the servos and the sensors: the inner loop's
    own plugin writes ROLL. A declared simulator is not refused for it."""
    f = flight()
    database.get_raw_item("ILENG").writers.append("xplane")
    database.get_raw_item("ROLL").writers.append("xplane")
    f.il.SIMULATOR = True
    f.engage()
    assert f.r("APENG") is True


def test_an_inner_loop_that_is_not_a_simulator_still_needs_one(flight, database):
    f = flight()
    database.get_raw_item("ILENG").writers.append("xplane")
    database.get_raw_item("ROLL").writers.append("xplane")
    f.press("AP")
    f.step(0.5)
    assert f.r("APENG") is False
    assert f.r("APMSG") == "Monitor not independent: ROLL from the inner loop"
