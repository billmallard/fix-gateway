# FUELRING2 (AER-8913, fix-gateway#680): the settled basis over whole
# flights, on the computer with a clock the test owns.  pyEfis
# docs/fuel_range_rings.md (FUELRING1) is the design.
#
# - The model trip of section 1.2: never high in the descent.
# - A racetrack hold, and a level turn onto a leg with the wind reversed:
#   each test states the basis error it gives, with the track term (the
#   build) and without it (track_deg 360), so the PR can say what the settle
#   test needs.
#
# Error = FUELDEST minus the fuel aboard at the destination: negative reads
# low, positive reads high, the unsafe direction.  The basis error is the
# basis's fuel per nm minus the fuel per nm actually flown to the
# destination after it, times the distance to go.
import math

import pytest

from fixgw.plugins.fuel.basis import HELD, PLANNED, SETTLED, Basis
from fixgw.plugins.fuel.computer import Computer
from tests.plugins.fuel.test_computer import ok

TANKS = (0.0, False, False, False, True)


def ok_(v):
    return (v, False, False, False, True)


class Flight:
    """The computer fed once a second, as the plugin's tick feeds it."""

    def __init__(self, load, **basis):
        self.c = Computer(start_rpm=500, tol_s=2.0, stop_s=10.0, basis=Basis(**basis))
        ok(self.c, "1 SET %g" % load, capacity=999.9)
        self.t = 0.0
        self.rows = []

    def second(self, ff, gs, tas, vs, track, dist, **tag):
        self.t += 1.0
        c = self.c
        c.tach(self.t, [(2400.0, True)])
        c.flow(self.t, ff, True)
        c.basis.sample(self.t, (ff, True), (gs, True), (vs, True), (track % 360.0, True))
        out = c.outputs((ff, False, False, False), TANKS, ok_(gs),
                        (dist, False, False, False, True, True), ok_(tas))
        est, per_nm, _, _ = c.basis.current(ok_(gs), ok_(tas))
        self.rows.append(dict(tag, t=self.t, fod=out["FUELDEST"][0], fail=out["FUELDEST"][3],
                              est=est, per_nm=per_nm, dist=dist))

    def errors(self):
        """The truth is FUELREM at the destination, the computer's own
        integral, so the error is the projection's alone."""
        truth = self.c.remaining()[0]
        for r in self.rows:
            r["err"] = r["fod"] - truth
        return self.rows


# ---- the model trip (section 1.2) --------------------------------------
def model_trip(dist_nm=150.0, cruise_ft=8500.0, wind_kt=-20.0):
    """pyEfis tools/fuelring_replay.py model_flight, one row a second: a
    full-rich climb at 100 KIAS, a leaned 16 gph cruise at 145 KIAS, a 500
    fpm descent at 11 gph, a 20 kt headwind.  A model, not a measurement."""
    f = Flight(80.0, cruise_ff_gph=16.0, cruise_tas_kt=165.0)
    alt, flown, phase = 50.0, 0.0, "climb"
    while flown < dist_nm:
        sigma = (1 - 6.8756e-6 * alt) ** 4.2559
        if phase == "climb":
            ias, vs = 100.0, 900.0 - 400.0 * alt / 8500.0
            ff = 26.0 * (0.75 + 0.25 * sigma)
            if alt >= cruise_ft:
                phase, alt = "cruise", cruise_ft
        if phase == "cruise":
            ias, vs, ff = 145.0, 0.0, 16.0
            tas = ias / math.sqrt(sigma)
            if dist_nm - flown <= (cruise_ft - 1000.0) / 500.0 / 60.0 * (tas + 10 + wind_kt):
                phase = "descent"
        if phase == "descent":
            ias, vs, ff = 150.0, -500.0, 11.0
            if alt <= 1000.0:
                ias, vs, ff = 110.0, 0.0, 10.0
        tas = ias / math.sqrt(sigma)
        gs = tas + wind_kt
        f.second(ff, gs, tas, vs, 90.0, dist_nm - flown, phase=phase, alt=alt)
        alt += vs / 60.0
        flown += gs / 3600.0
    return f.errors()


def test_the_model_trip_is_never_high_in_the_descent():
    rows = model_trip()
    descent = [r["err"] for r in rows if r["phase"] == "descent"]
    assert descent and max(descent) <= 0.0, max(descent)
    first = next(i for i, r in enumerate(rows) if r["est"] == SETTLED)
    assert max(r["err"] for r in rows[first:]) <= 0.0
    # The spike's figures for `settled` (section 1.2): +1.8 gal one minute
    # after takeoff on the plan (S1, the unflown climb charged at cruise
    # fuel per mile), -1.2 at the top of descent, -0.4 mid-descent.  As
    # shipped (this instant's FUELFT / GS) the first read -29.0.
    assert rows[59]["est"] == PLANNED and rows[59]["err"] == pytest.approx(1.8, abs=0.2)
    tod = next(i for i, r in enumerate(rows) if r["phase"] == "descent")
    assert rows[tod]["est"] == HELD and rows[tod]["err"] == pytest.approx(-1.2, abs=0.2)
    mid = (tod + len(rows)) // 2
    assert rows[mid]["err"] == pytest.approx(-0.4, abs=0.2)


# ---- the airplane in a wind --------------------------------------------
class Air:
    """A level airplane in a steady wind: position in nm east and north."""

    def __init__(self, flight, tas, ff, wind_from, wind_kt, heading):
        self.f, self.tas, self.ff = flight, tas, ff
        w = math.radians(wind_from + 180.0)           # the wind blows toward
        self.wind = (wind_kt * math.sin(w), wind_kt * math.cos(w))
        self.hdg, self.x, self.y = heading, 0.0, 0.0

    def fly(self, seconds, dist, turn_dps=0.0, **tag):
        for _ in range(int(seconds)):
            self.hdg = (self.hdg + turn_dps) % 360.0
            h = math.radians(self.hdg)
            vx = self.tas * math.sin(h) + self.wind[0]
            vy = self.tas * math.cos(h) + self.wind[1]
            self.x += vx / 3600.0
            self.y += vy / 3600.0
            gs, trk = math.hypot(vx, vy), math.degrees(math.atan2(vx, vy))
            self.f.second(self.ff, gs, self.tas, 0.0, trk, dist(self.x, self.y), **tag)


def hold(leg_s, hold_tas, hold_ff, track_deg=30.0, laps=4, beyond_nm=40.0):
    """Inbound on 090 into a 20 kt headwind at 150 KTAS and 16 gph, then a
    racetrack at the fix (standard-rate right turns).  While holding,
    FPLDESTDIS is the distance to the fix plus the 40 nm beyond it, as the
    engine has it.  Returns the hold's FUELEST states and the basis error
    at each of its seconds: gal high over the 40 nm flown after it at the
    inbound cruise (16 gph at 130 kt)."""
    f = Flight(60.0, track_deg=track_deg)
    a = Air(f, 150.0, 16.0, 90.0, 20.0, 90.0)
    fix = (20.0, 0.0)
    to_fix = lambda x, y: math.hypot(fix[0] - x, fix[1] - y) + beyond_nm  # noqa: E731
    a.fly(20.0 / 130.0 * 3600.0, to_fix, phase="inbound")
    a.tas, a.ff = hold_tas, hold_ff
    for _ in range(laps):
        a.fly(60, to_fix, turn_dps=3.0, phase="hold")
        a.fly(leg_s, to_fix, phase="hold")
        a.fly(60, to_fix, turn_dps=3.0, phase="hold")
        a.fly(leg_s, to_fix, phase="hold")
    in_hold = [r for r in f.rows if r["phase"] == "hold"]
    high = [(16.0 / 130.0 - r["per_nm"]) * beyond_nm for r in in_hold]
    return [r["est"] for r in in_hold], max(high), min(high)


def test_a_one_minute_hold_is_held_at_the_cruise_rate():
    """The usual racetrack, 1 min legs: the track term restarts the window
    at every turn, so the basis stays the inbound cruise's for the whole
    hold, at the hold speed or at cruise power, and is right for the miles
    after it.  Without the track term the hold settles on its own mean
    groundspeed (and flow), which the downwind leg raises: 1.4 gal high at a
    120 kt, 12 gph hold, 1.1 gal at cruise power."""
    for tas, ff, without in ((120.0, 12.0, 1.41), (150.0, 16.0, 1.08)):
        states, high, low = hold(60, tas, ff)
        assert SETTLED not in states[30:], (tas, ff)    # once the first turn is under way
        assert high == pytest.approx(0.0, abs=0.01) and low == pytest.approx(0.0, abs=0.01)
        states, high, low = hold(60, tas, ff, track_deg=360.0)
        assert SETTLED in states and high == pytest.approx(without, abs=0.05), (tas, ff, high)


def test_a_long_leg_hold_settles_on_the_leg_it_caught():
    """4 min legs, longer than the 2 min window: each straight leg settles
    after its first 2 minutes, at that leg's flow over that leg's
    groundspeed.  The downwind leg (140 kt at 12 gph, or 170 kt at 16)
    reads 1.5 gal (1.2 gal) high over the 40 nm.  The track term cannot see
    it, and FPLDESTDIS not shrinking in the hold does not stop it: only a
    groundspeed term (the closure on FPLDESTDIS against GS) would."""
    for tas, ff, high_gal in ((120.0, 12.0, 1.49), (150.0, 16.0, 1.16)):
        states, high, low = hold(240, tas, ff)
        assert SETTLED in states[300:]
        assert high == pytest.approx(high_gal, abs=0.05) and low >= -0.01, (tas, ff, high)


def wind_reversal(track_deg=30.0, back_nm=60.0):
    """Cruise east at 150 KTAS and 16 gph with a 20 kt tailwind (170 kt),
    settled; then a standard-rate level turn back west into it (130 kt) to a
    destination ``back_nm`` ahead, loaded as the turn begins."""
    f = Flight(60.0, track_deg=track_deg)
    a = Air(f, 150.0, 16.0, 270.0, 20.0, 90.0)
    a.fly(600, lambda x, y: 200.0, phase="east")
    x0 = a.x
    dest = lambda x, y: max(0.0, x - (x0 - back_nm))  # noqa: E731
    a.fly(60, dest, turn_dps=3.0, phase="turn")
    a.fly(back_nm / 130.0 * 3600.0, dest, phase="west")
    rows = f.errors()
    after = [r for r in rows if r["phase"] != "east"]
    worst = max(r["err"] for r in after)
    high_s = sum(1 for r in after if r["err"] > 0.1)
    return after, worst, high_s


def test_a_turn_onto_a_reversed_wind_reads_high_until_it_settles():
    """The track term turns the old leg's basis from SETTLED to HELD at the
    turn, but HELD is still the old leg's fuel per nm (16 gph over 170 kt)
    charged at 130 kt: 2.0 gal high over the 60 nm, for the turn and the 2
    minutes after it (170 s above 0.1 gal).  Without the track term the
    window's mean slides from the old leg to the new over the same time: as
    high at first, for 147 s, and labelled SETTLED.  Neither settle term
    removes it; a held basis that took this instant's wind component would."""
    after, worst, high_s = wind_reversal()
    assert worst == pytest.approx(2.0, abs=0.05)
    assert high_s == pytest.approx(170, abs=5)
    assert after[0]["est"] == SETTLED and after[100]["est"] == HELD
    assert after[-1]["est"] == SETTLED and abs(after[-1]["err"]) < 0.05
    after, worst, high_s = wind_reversal(track_deg=360.0)
    assert worst == pytest.approx(2.0, abs=0.05)
    assert high_s == pytest.approx(147, abs=5)
    assert HELD not in {r["est"] for r in after}
