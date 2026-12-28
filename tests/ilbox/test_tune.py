#  SPDX-License-Identifier: GPL-2.0-or-later
"""The tune sequence of our own inner loop (ILOOP3, fix-gateway#754).

``fixgw.ilbox.tune`` flies doublets, fits the airframe and sets the core's
gains, from scratch (doc/own_inner_loop.md section 7). Here: the fit against
a model whose coefficients are known (ATTSIM1's SR22 from its surfaces), the
gain rules against their own targets, the sequence's guards, and the box's
``--tune`` driver over a model of X-Plane's servo entry. The proof that the
gains fly is ``test_flight.py``: section 8's tests on the sequence's gains,
on the SR22 model and on JSBSim's c172.
"""

import argparse
import json
import logging
import math
import threading
import time

import pytest

from fixgw.ilbox import __main__ as box_main
from fixgw.ilbox import tune
from fixgw.ilbox.core import Core
from fixgw.ilbox.host import OVERRIDE, SERVO_P, SERVO_R
from tests.core_flown import (SR22_V_FAST, SR22_V_LOW, SR22_VY, STEP_S, ModelLink, dll, fly_tune,
                              sr22_tuned)
from tests.sr22_model import LIFT_K
from tests.sr22_surface import L_DA, L_P, M_ALPHA, M_DE, M_Q, V0, SurfaceAirframe
from tests.standin_inner_loop import G_MPS2, KT_TO_MPS


def truth_at(tas_kt):
    """The SR22 model's own coefficients at ``tas_kt``, in the fit's terms.
    ``k_turn`` here is the same stiffness-only formula as ``tune.turn_gain``,
    so it checks the fit, not what a turn needs: the pitch damping's share
    is left out of both (AERO on #829)."""
    v = tas_kt * KT_TO_MPS
    w, u = (v / V0) ** 2, v / V0
    z_alpha = G_MPS2 * LIFT_K * v           # dgamma/dt per radian of alpha, wings level
    n_alpha_deg = LIFT_K * v * v / math.degrees(1.0)
    return {"m_alpha": w * M_ALPHA, "m_de": w * M_DE, "z_alpha": z_alpha, "l_da": w * L_DA,
            "l_p": u * L_P, "m_q": u * M_Q, "k_turn": -M_ALPHA / (M_DE * n_alpha_deg)}


def test_the_sequence_finishes_from_no_gains_in_about_autotunes_time():
    r = sr22_tuned()
    assert r["status"] == "done", r.get("why")
    assert r["seconds"] < 240.0                 # AUTOTUNE took 3.9 min on the SR22 (AFC8b)
    for k in tune.GAINS:
        assert r["params"][k] >= 0.0
    assert r["params"]["k_t"] > 0 and r["params"]["k_phi"] > 0 and r["params"]["k_turn"] > 0
    # Each axis was flown open loop at both speeds, each fitted once.
    for axis in ("pitch_inputs", "roll_inputs"):
        assert sum(1 for i in r[axis] if i["fitted"]) == 2


def test_it_starts_from_no_gain_of_anyones():
    core = Core(dll())                          # ILOOP2's proposals for the SR22
    assert core.params.k_t > 0
    tune.TuneSequence(core, SR22_VY, SR22_V_LOW, SR22_V_FAST)
    for k in tune.GAINS:
        assert getattr(core.params, k) == 0.0


def test_the_fit_finds_the_sr22_models_own_coefficients():
    """The model's coefficients are known, so the fit can be checked.
    The roll mode, the elevator and the pitch stiffness come out within a
    tenth, and the path's lift, ``z_alpha``, which sets ``k_turn``, within
    15%. ``m_q`` is the weakest, within half: the fit trades it against
    ``z_alpha``, and the loop's damping goes with their sum. The tolerances
    are what the fit achieves, stated, not a target."""
    fits = sr22_tuned()["fits"]
    for name in ("pitch_v_ref", "pitch_vy"):
        f = fits[name]
        t = truth_at(f["tas_kt"])
        assert f["r2_q"] > 0.9 and f["r2_theta"] > 0.99 and f["r2_vs"] > 0.99
        assert f["m_de"] == pytest.approx(t["m_de"], rel=0.10), name
        assert f["m_alpha"] == pytest.approx(t["m_alpha"], rel=0.10), name
        assert f["z_alpha"] == pytest.approx(t["z_alpha"], rel=0.15), name
        assert f["m_q"] == pytest.approx(t["m_q"], rel=0.5), name
        assert f["vsi_lag_s"] == pytest.approx(1.0, rel=0.1), name     # ALT_LAG_S
    for name in ("roll_v_ref", "roll_vy"):
        f = fits[name]
        t = truth_at(f["tas_kt"])
        assert f["l_da"] == pytest.approx(t["l_da"], rel=0.05), name
        assert f["l_p"] == pytest.approx(t["l_p"], rel=0.10), name
    f = fits["pitch_v_ref"]
    assert tune.turn_gain(f) == pytest.approx(truth_at(f["tas_kt"])["k_turn"], rel=0.15)


def test_the_schedule_holds_on_the_sr22_model_between_the_two_speeds():
    """The model's moments go with TAS squared, as the schedule assumes:
    the fits at the two speeds agree once moved by dynamic pressure."""
    rep = sr22_tuned()["report"]
    assert rep["pitch_at_v2"]["m_de_over_schedule"] == pytest.approx(1.0, abs=0.1)
    assert rep["roll_at_v2"]["l_da_over_schedule"] == pytest.approx(1.0, abs=0.1)


def test_the_pitch_gains_meet_their_target_on_the_fit():
    """In to 5% of a step in 1 s, no more than 5% over, with the delay."""
    f = sr22_tuned()["fits"]["pitch_v_ref"]
    k_t, k_q, k_ti, fig = tune.pitch_gains(f, 0.03)
    assert fig["settle_s"] <= tune.PITCH_SETTLE_S
    assert fig["overshoot"] <= tune.PITCH_BAND
    t, y = tune.pitch_step(f, k_t, k_q, k_ti, 1.0, 0.03)
    assert all(abs(v - 1.0) <= tune.PITCH_BAND for v in y[t >= tune.PITCH_SETTLE_S])


@pytest.mark.parametrize("l_p", [-1.0, -12.0])
def test_the_roll_gains_meet_their_target_damped_or_not(l_p):
    """A lightly damped airframe gets a rate gain for zeta 0.8; one that
    damps itself more gets none, and its slower root is put at the target."""
    fit = {"l_p": l_p, "l_da": 300.0}
    k_phi, k_p, _k_pi = tune.roll_gains(fit)
    roots = sorted(tune.roll_poles(fit, k_phi, k_p), key=lambda z: z.real)
    w = 4.0 / (tune.ROLL_ZETA * tune.ROLL_SETTLE_S)
    if l_p == -1.0:
        assert k_p > 0
        assert abs(roots[0]) == pytest.approx(w, rel=1e-6)
        assert -roots[0].real / abs(roots[0]) == pytest.approx(tune.ROLL_ZETA, rel=1e-6)
    else:
        assert k_p == 0.0
        assert -roots[-1].real == pytest.approx(tune.ROLL_ZETA * w, rel=1e-6)


def test_the_clamp_on_s_keeps_half_the_gain_margin_at_the_fastest_speed():
    """AERO 10: a pitot reading low at Vno puts s at its clamp; the loop's
    gain then rises by s_max / s_true, which must be no more than half
    the margin there."""
    r = sr22_tuned()
    p, rep = r["params"], r["report"]
    s_fast = (p["v_ref_kias"] / SR22_V_FAST) ** 2
    assert p["s_min"] == pytest.approx(s_fast)
    assert p["s_max"] / s_fast <= tune.GM_SHARE * rep["gain_margin_fast"] * (1 + 1e-9)
    # and the margin is a real one: the loop at s_max over s_true goes unstable at twice that
    fit = tune.at_speed(r["fits"]["pitch_v_ref"], SR22_V_FAST,
                        r["fits"]["pitch_v_ref"]["tas_kt"] * SR22_V_FAST / p["v_ref_kias"])
    gm, _w = tune.loop_margin(fit, p["k_t"], p["k_q"], p["k_ti"], p["s_max"], rep["loop_delay_s"])
    assert gm == pytest.approx(1.0 / tune.GM_SHARE, rel=0.02) or gm > 1.0 / tune.GM_SHARE


def test_a_longer_delay_takes_gain_margin_away():
    f = sr22_tuned()["fits"]["pitch_v_ref"]
    p = sr22_tuned()["params"]
    margins = [tune.loop_margin(f, p["k_t"], p["k_q"], p["k_ti"], 1.0, d)[0] for d in (0.02, 0.05, 0.1)]
    assert margins[0] > margins[1] > margins[2] > 1.0


def test_the_pilot_on_the_yoke_stops_it_and_it_lets_go():
    air = SurfaceAirframe(tas_kt=160.0, alt_ft=7000.0)
    seq = tune.TuneSequence(Core(dll()), SR22_VY, SR22_V_LOW, SR22_V_FAST)
    x = {"pitch": air.pitch, "roll": air.bank, "q": air.q, "p": air.p, "ias": air.ias_kt,
         "tas_ms": air.tas_kt * KT_TO_MPS, "alt": air.alt_ind, "vs": air.vsi_fpm}
    for _ in range(50):
        assert seq.step(x, STEP_S) is not None
    assert seq.step(dict(x, yoke_p=0.1), STEP_S) is None
    assert seq.result["status"] == "stopped"
    assert seq.result["why"] == "the pilot took the controls"
    assert not seq.core.state.engaged


def test_it_refuses_an_airplane_not_trimmed_wings_level():
    air = SurfaceAirframe(tas_kt=160.0, alt_ft=7000.0, bank=12.0)
    seq = fly_tune(air, Core(dll()), SR22_VY, SR22_V_LOW, SR22_V_FAST)
    assert seq.result["status"] == "stopped"
    assert seq.result["why"].startswith("not trimmed")
    assert seq.t < 0.1


def test_a_paused_simulator_moves_nothing():
    air = SurfaceAirframe(tas_kt=160.0, alt_ft=7000.0)
    seq = tune.TuneSequence(Core(dll()), SR22_VY, SR22_V_LOW, SR22_V_FAST)
    x = {"pitch": air.pitch, "roll": air.bank, "q": air.q, "p": air.p, "ias": air.ias_kt,
         "tas_ms": air.tas_kt * KT_TO_MPS, "alt": air.alt_ind, "vs": air.vsi_fpm}
    for _ in range(200):                        # into the roll input
        out = seq.step(x, STEP_S)
    t, phase = seq.t, seq.phase
    for _ in range(100):
        assert seq.step(x, 0.0) == out
    assert (seq.t, seq.phase) == (t, phase)


class TunedLink(ModelLink):
    """``ModelLink`` that flies its own model a step at each poll, on the
    surfaces last written: X-Plane's servo entry, as the box's ``--tune``
    sees it. X-Plane's servos start on, as at the hand-over."""

    def __init__(self, air):
        self.t = 0.0
        self.air = air
        super().__init__(self)
        self.servos_on = True
        self.writes = []

    def poll(self):
        if self.override > 0.5 and not self.servos_on:
            self.air.surfaces(*self.surfaces())
        self.air.step(STEP_S)
        self.t += STEP_S
        self.simt += STEP_S
        super().poll()

    def dref(self, name, value):
        self.writes.append((name, float(value)))
        super().dref(name, value)

    def gap_summary(self):
        return "model"


def test_the_boxs_tune_driver_flies_it_and_writes_a_record_the_box_can_fly(tmp_path):
    link = TunedLink(SurfaceAirframe(tas_kt=160.0, alt_ft=7000.0))
    out = tmp_path / "tune.json"
    # The fits in line: on a model run as fast as it goes, a fit aside
    # would take an unknown share of the flight (test_a_fit_aside_...).
    args = argparse.Namespace(xplane="model", xplane_port=0, tune=str(out), vy=SR22_VY,
                              v_low=SR22_V_LOW, v_fast=SR22_V_FAST, fit_aside=False)
    status = box_main.tune(args, Core(dll()), threading.Event(), logging.getLogger("test"),
                           link=link, clock=lambda: link.t, wait=lambda s: None)
    assert status == 0
    rec = json.loads(out.read_text())
    assert rec["status"] == "done", rec.get("why")
    assert rec["trace_fields"][0] == "t" and len(rec["trace"]) > 1000
    # It asked X-Plane's servos off, flew the servo entry, and handed it back.
    assert not link.servos_on
    assert (OVERRIDE, 1.0) in link.writes
    assert link.writes[-3:] == [(SERVO_P, 0.0), (SERVO_R, 0.0), (OVERRIDE, 0.0)]
    # The record loads as the box's --params.
    params = tune.params_of(rec)
    core = Core(dll(), **params)
    assert core.params.k_t == pytest.approx(rec["params"]["k_t"], rel=1e-6)
    with pytest.raises(ValueError):
        tune.params_of(dict(rec, status="stopped", why="bank 30.0 deg"))


def test_a_fit_aside_keeps_the_airplane_flying_until_it_is_done(monkeypatch):
    """In real time a fit takes seconds: the surfaces go on as they were
    through the free response, every step, until the fit comes back."""
    gate, started = threading.Event(), threading.Event()
    real = tune.fit_roll

    def slow(samples):
        started.set()
        gate.wait(10.0)
        return real(samples)
    monkeypatch.setattr(tune, "fit_roll", slow)
    air = SurfaceAirframe(tas_kt=160.0, alt_ft=7000.0)
    seq = tune.TuneSequence(Core(dll()), SR22_VY, SR22_V_LOW, SR22_V_FAST, fit_aside=True)

    def step():
        x = {"pitch": air.pitch, "roll": air.bank, "q": air.q, "p": air.p, "ias": air.ias_kt,
             "tas_ms": air.tas_kt * KT_TO_MPS, "alt": air.alt_ind, "vs": air.vsi_fpm}
        out = seq.step(x, STEP_S)
        air.surfaces(*out)
        air.step(STEP_S)
        return out
    while not started.is_set():                                 # to the first roll fit
        step()
        assert seq.t < 60.0
    held = [step() for _ in range(100)]                         # the fit is out
    assert seq.phase == "roll at v_ref" and seq.core.params.k_phi == 0.0
    assert all(o is not None for o in held)
    gate.set()
    end = time.monotonic() + 60.0                                # the fit's own time, on the wall
    while seq.phase == "roll at v_ref" and time.monotonic() < end:
        step()
        time.sleep(0.002)
    assert seq.phase == "pitch at v_ref"
    assert seq.core.params.k_phi > 0.0
    assert seq.result["fit_seconds"][0] >= 2.0


def test_with_hold_the_box_flies_until_x_planes_servos_take_it(tmp_path):
    """The hand-over: the record is written at once, and the core holds
    the airplane on the sequence's gains until X-Plane's servos come on,
    so it is never left with no one flying it."""
    out = tmp_path / "tune.json"
    link = TunedLink(SurfaceAirframe(tas_kt=160.0, alt_ft=7000.0))
    seen = {}
    poll = link.poll

    def poll_and_take():
        poll()
        if out.exists() and "at" not in seen:
            seen["at"], seen["pitch"] = link.t, link.air.pitch
        if "at" in seen and link.t - seen["at"] >= 10.0:
            link.servos_on = True               # the next pilot engages
    link.poll = poll_and_take
    args = argparse.Namespace(xplane="model", xplane_port=0, tune=str(out), vy=SR22_VY,
                              v_low=SR22_V_LOW, v_fast=SR22_V_FAST, fit_aside=False, hold=60.0)
    assert box_main.tune(args, Core(dll()), threading.Event(), logging.getLogger("test"),
                         link=link, clock=lambda: link.t, wait=lambda s: None) == 0
    rec = json.loads(out.read_text())
    assert rec["hand_over"].startswith("X-Plane's servos took it after 1")
    assert abs(link.air.pitch - seen["pitch"]) < 1.0 and abs(link.air.bank) < 1.0
    assert link.writes[-3:] == [(SERVO_P, 0.0), (SERVO_R, 0.0), (OVERRIDE, 0.0)]


def rolling_off(air, p_dps=1.5):
    """``air`` left hands off rolling away at ``p_dps``, as X-Plane's SR22 did
    once its own servos let go (session t1, ``doc/evidence/iloop3/``): a
    steady roll moment the pilot's trim does not hold."""
    v = air.v
    w, u = (v / V0) ** 2, v / V0
    air.l_0 = -u * L_P * p_dps / w
    air.p = p_dps
    return air


def test_an_airframe_rolling_off_hands_off_still_tunes():
    """Session t1 stopped on the bank guard: hands off, X-Plane's SR22 rolled
    right at 1.5 deg/s, and the roll inputs, flown open loop and made bigger
    try by try, took 13 s. One balanced roll input and a short free response
    get the wings held on the roll's fit within about 5 s."""
    air = rolling_off(SurfaceAirframe(tas_kt=160.0, alt_ft=7000.0))
    seq = fly_tune(air, Core(dll()), SR22_VY, SR22_V_LOW, SR22_V_FAST)
    assert seq.result["status"] == "done", seq.result.get("why")
    roll = [row for row in seq.trace if row[1] in ("settle", "roll at v_ref")]
    assert max(abs(row[3]) for row in roll) < 15.0
    assert dict(seq.result["phases"])["pitch at v_ref"] < 10.0


def test_the_delay_margin_is_the_extra_delay_that_makes_the_loop_marginal():
    """AERO on #829: at the clamp's end at Vno the gain margin is a delay
    margin. Adding the reported extra delay leaves the loop at a gain
    margin of 1."""
    r = sr22_tuned()
    p, rep = r["params"], r["report"]
    f = r["fits"]["pitch_v_ref"]
    fast = tune.at_speed(f, SR22_V_FAST, f["tas_kt"] * SR22_V_FAST / p["v_ref_kias"])
    extra = rep["delay_margin_fast_at_s_max_s"]
    assert 0.0 < extra < rep["delay_margin_fast_s"]
    gm, _w = tune.loop_margin(fast, p["k_t"], p["k_q"], p["k_ti"], p["s_max"],
                              rep["loop_delay_s"] + extra)
    assert gm == pytest.approx(1.0, abs=0.08)
    assert rep["pitch_step"]["target_met"] is True
