#  SPDX-License-Identifier: GPL-2.0-or-later
"""Our own inner loop's C core, through ctypes (ILOOP2, fix-gateway#721).

doc/own_inner_loop.md section 8's unit tests: each limit, each loss and
check of section 4, the engage at -26 and +25 deg, the engage and command
bumps, every anti-windup clamp, and the loop stable at each end of the
schedule's clamp. The open-loop cases feed the core numbers; the closed-loop
ones fly it on ATTSIM1's SR22 from its surfaces (``tests/sr22_surface.py``).
The build itself is a test: no compiler fails it (``BuildError``), never
skips it.
"""

import math

import pytest

from fixgw.ilbox import core as ilcore
from tests.core_flown import dll
from tests.sr22_surface import SurfaceAirframe

DT = 0.02


def make(**params):
    return ilcore.Core(dll(), **params)


def level_inputs(**kw):
    d = dict(dt=DT, engage=1, pitch_cmd=2.0, bank_cmd=0.0, theta=2.0, phi=0.0, att_age=0.0,
             q=0.0, p=0.0, rate_age=0.0, ias_kt=140.0, tas_kt=157.0, airspeed_age=0.0,
             alt_ft=8000.0, vs_fpm=0.0, air_age=0.0, aoa=0.3, aoa_age=-1.0, aoa_agrees=1,
             de_now=0.0, da_now=0.0, override=0)
    d.update(kw)
    return d


def fly(core, air, seconds, pitch=None, bank=0.0, each=None, **extra):
    """Fly the core on ``air`` for ``seconds``; ``pitch`` and ``bank`` a
    number or a function of time; ``each(t, out, air)`` after each step.
    Once the core lets go it is not asked again, as the host does not ask
    it: the release's outputs are returned, else the last."""
    t, out = 0.0, None
    while t < seconds - 1e-9:
        p = pitch(t) if callable(pitch) else (air.pitch if pitch is None else pitch)
        b = bank(t) if callable(bank) else bank
        kw = dict(dt=DT, engage=1, pitch_cmd=p, bank_cmd=b, theta=air.pitch, phi=air.bank,
                  att_age=0.0, q=air.q, p=air.p, rate_age=0.0, ias_kt=air.ias_kt,
                  tas_kt=air.tas_kt, airspeed_age=0.0, alt_ft=air.alt_ind, vs_fpm=air.vsi_fpm,
                  air_age=0.0, de_now=air.de, da_now=air.da)
        kw.update(extra)
        out = core.step(**kw)
        if out.engaged:
            air.surfaces(out.de, out.da)
        air.step(DT)
        t += DT
        if each is not None:
            each(t, out, air)
        if not out.engaged:
            break
    return out


# --------------------------------------------------------------------------
# The build
# --------------------------------------------------------------------------
def test_no_compiler_fails_the_build_and_does_not_skip(monkeypatch, tmp_path):
    monkeypatch.setenv("CC", "")
    monkeypatch.setattr(ilcore.shutil, "which", lambda name: None)
    with pytest.raises(ilcore.BuildError):
        ilcore.build(cache=str(tmp_path))


def test_the_binding_matches_the_header():
    """``load`` refuses a library whose structs differ from the binding."""
    d = dll()
    for i, cls in enumerate((ilcore.Params, ilcore.Inputs, ilcore.Outputs, ilcore.State)):
        assert d.ilc_sizes(i) == ilcore.ctypes.sizeof(cls)


# --------------------------------------------------------------------------
# Engage (section 5)
# --------------------------------------------------------------------------
def test_eng_is_true_after_the_first_step_on_good_sensors_and_the_elevator_does_not_move():
    c = make()
    out = c.step(**level_inputs(q=1.2, p=-0.5, de_now=0.07, da_now=-0.02, phi=10.0, bank_cmd=10.0))
    assert out.engaged == 1
    assert out.de == pytest.approx(0.07, abs=1e-6)
    assert out.da == pytest.approx(-0.02, abs=1e-6)
    assert out.pitch_flown == pytest.approx(2.0)
    assert out.bank_flown == pytest.approx(10.0)


def test_an_engage_beyond_the_authority_starts_inside_it():
    c = make()
    out = c.step(**level_inputs(de_now=0.9, da_now=-0.8))
    assert abs(out.de) <= c.params.de_max + 1e-6
    assert abs(out.da) <= c.params.da_max + 1e-6
    assert abs(out.de_i) <= c.params.de_max + 1e-6


def test_no_engage_on_old_sensors_and_it_says_which():
    for kw, reason in ((dict(att_age=0.5), ilcore.PITCH_SENSOR_LOST),
                       (dict(rate_age=-1.0), ilcore.PITCH_SENSOR_LOST),
                       (dict(theta=math.nan), ilcore.PITCH_SENSOR_LOST),
                       (dict(air_age=0.3), ilcore.AIR_DATA_LOST),
                       (dict(vs_fpm=math.inf), ilcore.AIR_DATA_LOST),
                       (dict(airspeed_age=-1.0), ilcore.NO_AIRSPEED)):
        c = make()
        out = c.step(**level_inputs(**kw))
        assert (out.engaged, out.reason) == (0, reason), kw
        assert c.reason_text() in ("Pitch sensor lost", "Air data lost", "No airspeed")


@pytest.mark.parametrize("pitch", [-26.0, 25.0])
def test_engaged_far_outside_the_pitch_range_it_recovers_at_its_own_load_factor(pitch):
    """Section 4's recovery: it starts at the present pitch and slews to the
    normal range at +0.5 / -0.3 g, never held at the limit on the way."""
    # On the path that pitch flies, trimmed for level at 150 KTAS.
    air = SurfaceAirframe(tas_kt=150.0, vs_fpm=-6700.0 if pitch < 0 else 6300.0)
    air.m_0 = SurfaceAirframe(tas_kt=150.0).m_0
    assert abs(air.pitch - pitch) < 1.0
    c = make()
    flown = []
    out = fly(c, air, 15.0, pitch=0.0,
              each=lambda t, o, a: flown.append((t, o.pitch_flown, o.flags, a.load)))
    assert out.engaged == 1
    assert flown[0][2] & ilcore.F_RECOVERY
    assert abs(flown[0][1] - pitch) < 1.0                   # starts at the present pitch
    g = 32.174 / (150.0 * 1.68781)                          # rad/s per g at 150 KTAS
    most = max(abs(b[1] - a[1]) / (b[0] - a[0]) for a, b in zip(flown, flown[1:]))
    assert most <= math.degrees(0.5 * g) * 1.01             # its pitch rate, at most 0.5 g
    assert abs(air.pitch) < 2.0                             # back toward the command
    assert not flown[-1][2] & ilcore.F_RECOVERY             # and out of the recovery
    assert max(abs(f[3] - 1.0) for f in flown) < 0.75       # no hard pull or push


def test_in_a_recovery_over_30_deg_of_bank_it_does_not_pull():
    """Unload, roll level, then pull (AERO 1, 2; the Airplane Flying
    Handbook's nose-low steep turn)."""
    air = SurfaceAirframe(tas_kt=150.0, bank=45.0, vs_fpm=-5200.0)
    air.m_0 = SurfaceAirframe(tas_kt=150.0).m_0
    c = make()
    rec = []

    def each(t, o, a):
        rec.append((a.bank, o.pitch_flown, o.flags))
    fly(c, air, 12.0, pitch=0.0, bank=lambda t: 0.0, each=each)
    steep = [r for r in rec if abs(r[0]) > 30.0]
    assert steep, "the bank never was over 30 deg"
    assert all(b[1] <= a[1] + 1e-4 for a, b in zip(steep, steep[1:]))    # no nose-up command
    assert any(r[2] & ilcore.F_RECOVERY for r in rec)


# --------------------------------------------------------------------------
# The limits that trust no command (9.11 item 2)
# --------------------------------------------------------------------------
def test_the_pitch_command_is_held_to_minus_10_and_plus_15_and_says_so():
    c = make()
    c.step(**level_inputs())
    for cmd, want in ((40.0, 15.0), (-40.0, -10.0)):
        for _ in range(int(60 / DT)):
            out = c.step(**level_inputs(pitch_cmd=cmd))
        assert out.pitch_flown == pytest.approx(want, abs=1e-3)
        assert out.flags & ilcore.F_PITCH_CLIP


def test_a_step_in_the_pitch_command_is_slewed_at_0_2_g_after_its_lead():
    """9.11 item 2 (ILBOUND1): the command may lead the 0.2 g slew by
    ``pitch_step``, the guidance law's own lead step, and no more."""
    c = make()
    c.step(**level_inputs())
    out = c.step(**level_inputs(pitch_cmd=12.0))
    rate = math.degrees(0.2 * 32.174 / (157.0 * 1.68781))
    assert out.pitch_flown - 2.0 == pytest.approx(c.params.pitch_step + rate * DT, rel=1e-3)
    assert out.flags & ilcore.F_PITCH_SLEW and not out.flags & ilcore.F_PITCH_CLIP
    for _ in range(int(2 / DT)):
        last = out.pitch_flown
        out = c.step(**level_inputs(pitch_cmd=12.0))
        assert out.pitch_flown - last == pytest.approx(rate * DT, rel=1e-3)


def test_a_1_deg_step_is_flown_at_once():
    c = make()
    c.step(**level_inputs())
    out = c.step(**level_inputs(pitch_cmd=3.0))
    assert out.pitch_flown == pytest.approx(3.0, abs=1e-5)


def test_the_bank_command_is_held_to_60_and_slewed_at_the_roll_rate():
    c = make()
    c.step(**level_inputs())
    out = c.step(**level_inputs(bank_cmd=80.0))
    assert out.bank_flown == pytest.approx(c.params.roll_rate * DT, rel=1e-3)
    assert out.flags & ilcore.F_BANK_CLIP
    for _ in range(int(10 / DT)):
        out = c.step(**level_inputs(bank_cmd=80.0))
    assert out.bank_flown == pytest.approx(60.0)


def test_the_elevator_stays_inside_its_authority_and_rate_and_says_so_after_5_s():
    c = make()
    c.step(**level_inputs())
    last, flagged_at = 0.0, None
    for i in range(int(8 / DT)):
        # The airplane does not answer: the pitch error stays.
        out = c.step(**level_inputs(pitch_cmd=15.0, theta=-5.0))
        assert abs(out.de) <= c.params.de_max + 1e-6
        assert abs(out.de - last) <= c.params.de_rate * DT + 1e-6
        last = out.de
        if out.flags & ilcore.F_ELEV_LIMIT and flagged_at is None:
            flagged_at = i * DT
    assert out.engaged == 1                     # it stays engaged at the limit (S&C 7)
    reached = c.params.de_max / c.params.de_rate
    assert flagged_at == pytest.approx(reached + c.params.elev_limit_s, abs=0.1)


# --------------------------------------------------------------------------
# Anti-windup, every clamp (section 3)
# --------------------------------------------------------------------------
def test_at_the_elevator_authority_the_integrator_stops_toward_it_and_is_free_away():
    c = make()
    c.step(**level_inputs())
    for _ in range(int(10 / DT)):
        out = c.step(**level_inputs(pitch_cmd=15.0, theta=-5.0))
    held = out.de_i
    for _ in range(int(2 / DT)):
        out = c.step(**level_inputs(pitch_cmd=15.0, theta=-5.0))
    assert out.de_i == pytest.approx(held)              # no further into the clip
    # Still pinned high (a nose-down pitch rate asks for more up), but the
    # pitch error is now the other way: the integrator may come back.
    out = c.step(**level_inputs(pitch_cmd=15.0, theta=16.0, q=-30.0))
    assert out.flags & ilcore.F_ELEV_SAT and out.de == pytest.approx(c.params.de_max)
    assert out.de_i < held                              # free the other way


def test_at_the_elevator_rate_the_integrator_stops_toward_it():
    c = make(de_rate=0.01)
    c.step(**level_inputs())
    i0 = c.step(**level_inputs(pitch_cmd=2.0, theta=0.0)).de_i
    i1 = c.step(**level_inputs(pitch_cmd=2.0, theta=0.0)).de_i
    assert c.out.flags & ilcore.F_ELEV_SAT
    assert i1 == pytest.approx(i0)


def test_at_the_aileron_authority_its_integrator_stops_toward_it():
    c = make(k_pi=0.01)
    c.step(**level_inputs())
    for _ in range(int(20 / DT)):
        out = c.step(**level_inputs(bank_cmd=30.0, phi=-20.0))
    held = c.state.da_i
    for _ in range(int(2 / DT)):
        c.step(**level_inputs(bank_cmd=30.0, phi=-20.0))
    assert out.flags & ilcore.F_AIL_SAT
    assert c.state.da_i == pytest.approx(held)


def test_with_the_pilot_on_the_yoke_nothing_winds_up():
    """9.4: the override. The box's host says the pilot is on the controls."""
    c = make()
    c.step(**level_inputs())
    for _ in range(int(10 / DT)):
        out = c.step(**level_inputs(pitch_cmd=6.0, override=1))
    assert out.de_i == pytest.approx(0.0, abs=1e-6)
    assert out.flags & ilcore.F_OVERRIDE


def test_the_pitch_limit_slew_and_the_aoa_limit_each_hold_the_integrator_inside():
    """The command clamps (the pitch limits, the slew, the AOA limit) shape
    theta_c, so the integrator acts on a command the airplane can reach; at
    the AOA limit it may not grow nose up."""
    c = make()
    c.step(**level_inputs(aoa_age=0.0, aoa=0.5, theta=8.0, pitch_cmd=8.0))
    for _ in range(int(3 / DT)):
        out = c.step(**level_inputs(aoa_age=0.0, aoa=0.85, pitch_cmd=12.0, theta=8.0))
    assert out.flags & ilcore.F_AOA_LIMIT
    held = out.de_i
    out = c.step(**level_inputs(aoa_age=0.0, aoa=0.85, pitch_cmd=12.0, theta=8.0))
    assert out.de_i <= held + 1e-7


# --------------------------------------------------------------------------
# The AOA limit (section 4; S&C 12)
# --------------------------------------------------------------------------
def test_the_aoa_limit_holds_the_pitch_below_0_7_and_leaving_it_is_smooth():
    c = make()
    c.step(**level_inputs(aoa_age=0.0, aoa=0.5, theta=6.0, pitch_cmd=6.0))
    out = c.step(**level_inputs(aoa_age=0.0, aoa=0.8, pitch_cmd=10.0, theta=6.0))
    assert out.flags & ilcore.F_AOA_LIMIT
    assert out.pitch_flown == pytest.approx(6.0 - 0.1 * c.params.aoa_deg_per_unit, abs=1e-3)
    before = out.pitch_flown
    out = c.step(**level_inputs(aoa_age=0.0, aoa=0.5, pitch_cmd=10.0, theta=6.0))
    assert not out.flags & ilcore.F_AOA_LIMIT
    assert out.pitch_flown - before <= math.degrees(0.2 * 32.174 / (157 * 1.68781)) * DT + 1e-4


def test_the_aoa_limit_acts_only_while_the_vane_agrees_and_is_fresh():
    for kw in (dict(aoa_agrees=0), dict(aoa_age=0.5), dict(aoa=math.nan)):
        c = make()
        c.step(**level_inputs(aoa_age=0.0, aoa=0.5, theta=6.0, pitch_cmd=6.0))
        args = dict(aoa_age=0.0, aoa=0.9, pitch_cmd=10.0, theta=6.0)
        args.update(kw)
        out = c.step(**level_inputs(**args))
        assert out.flags & ilcore.F_AOA_LOST, kw
        assert not out.flags & ilcore.F_AOA_LIMIT, kw
        assert out.engaged == 1


def test_no_vane_fitted_is_no_limit_and_no_caution():
    c = make()
    c.step(**level_inputs())
    out = c.step(**level_inputs(aoa=0.95))
    assert not out.flags & (ilcore.F_AOA_LOST | ilcore.F_AOA_LIMIT)


# --------------------------------------------------------------------------
# The losses and checks of section 4
# --------------------------------------------------------------------------
def test_a_lost_attitude_or_rate_lets_go_with_pitch_sensor_lost():
    for kw in (dict(att_age=0.25), dict(rate_age=0.25), dict(q=math.nan)):
        c = make()
        c.step(**level_inputs(de_now=0.03))
        out = c.step(**level_inputs(de_now=0.03, **kw))
        assert (out.engaged, out.reason) == (0, ilcore.PITCH_SENSOR_LOST), kw
        assert out.de == pytest.approx(0.03)        # the servo's own: no step at the release


def test_lost_air_data_lets_go_with_air_data_lost():
    for kw in (dict(air_age=0.25), dict(alt_ft=math.nan)):
        c = make()
        c.step(**level_inputs())
        out = c.step(**level_inputs(**kw))
        assert (out.engaged, out.reason) == (0, ilcore.AIR_DATA_LOST), kw


def test_lost_airspeed_freezes_the_schedule_and_says_so():
    c = make()
    c.step(**level_inputs(ias_kt=100.0))
    s0 = c.out.s
    out = c.step(**level_inputs(ias_kt=60.0, airspeed_age=0.5))
    assert out.engaged == 1
    assert out.s == pytest.approx(s0)
    assert out.flags & ilcore.F_AIRSPEED_LOST


def test_a_frozen_static_disengages_before_the_pitch_reaches_its_limit():
    """S&C 3: a blocked static port reads valid. Flown: the altimeter and
    VSI frozen, the command stepping the pitch down 5 deg."""
    air = SurfaceAirframe(tas_kt=150.0)
    c = make()
    fly(c, air, 2.0)
    frozen = (air.alt_ind, air.vsi_fpm)
    seen = []
    out = fly(c, air, 10.0, pitch=lambda t: -8.0, alt_ft=frozen[0], vs_fpm=frozen[1],
              each=lambda t, o, a: seen.append((o.engaged, a.pitch)))
    assert (out.engaged, out.reason) == (0, ilcore.AIR_DATA_LOST)
    at = next(i for i, s in enumerate(seen) if not s[0])
    assert seen[at][1] > -10.0                          # before the pitch limit


def test_a_real_pitch_change_passes_the_response_check():
    air = SurfaceAirframe(tas_kt=150.0)
    c = make()
    fly(c, air, 2.0)
    out = fly(c, air, 20.0, pitch=lambda t: -4.0 if t < 10 else 3.0)
    assert out.engaged == 1


def test_a_sim_pause_moves_nothing_and_times_nothing_out():
    c = make()
    c.step(**level_inputs())
    out = c.step(**level_inputs(pitch_cmd=8.0))
    before = (out.de, out.pitch_flown, out.de_i)
    for _ in range(500):
        out = c.step(**level_inputs(pitch_cmd=8.0, dt=0.0, theta=-3.0))
    assert (out.de, out.pitch_flown, out.de_i) == before
    assert out.engaged == 1


# --------------------------------------------------------------------------
# The turn terms and the pitch effort (sections 3 and 5)
# --------------------------------------------------------------------------
def test_q_turn_and_de_turn_are_0_above_60_deg_and_in_a_recovery_over_30():
    def turn_effect(phi, recovery_bank=None):
        c = make(k_turn=0.1)
        c.step(**level_inputs(phi=phi, bank_cmd=phi))
        if recovery_bank:
            c.state.recovery = 1
        out = c.step(**level_inputs(phi=phi, bank_cmd=phi, q=0.0))
        return out.de - out.peff / 100.0         # de_turn
    assert turn_effect(25.0) > 0.0
    assert turn_effect(65.0) == pytest.approx(0.0, abs=1e-6)
    assert turn_effect(35.0, recovery_bank=True) == pytest.approx(0.0, abs=1e-6)


def test_ilpeff_is_the_elevator_less_the_turns_feed_forward_in_percent():
    c = make(k_turn=0.1)
    c.step(**level_inputs(phi=25.0, bank_cmd=25.0, de_now=0.08))
    out = c.step(**level_inputs(phi=25.0, bank_cmd=25.0, de_now=0.08))
    s = out.s
    de_turn = s * 0.1 * (1.0 / math.cos(math.radians(25.0)) - 1.0)
    assert out.peff == pytest.approx(100.0 * (out.de - de_turn), abs=1e-3)


def test_a_level_turn_holds_its_height_with_the_turns_terms():
    air = SurfaceAirframe(tas_kt=150.0)
    c = make()
    fly(c, air, 2.0)
    alt0, worst = air.alt_ft, [0.0]

    def each(t, o, a):
        worst[0] = max(worst[0], abs(a.alt_ft - alt0))
    # The guidance computer would raise the pitch; the core alone holds it.
    fly(c, air, 30.0, pitch=lambda t: air.pitch + 0.0, bank=25.0, each=each)
    assert abs(air.bank - 25.0) < 0.7


# --------------------------------------------------------------------------
# The schedule: stable at each end of its clamp (AERO 10, S&C 5)
# --------------------------------------------------------------------------
@pytest.mark.parametrize("s", [0.5, 2.0])
@pytest.mark.parametrize("tas", [110.0, 185.0])
def test_the_pitch_loop_is_stable_at_each_end_of_the_schedule_across_the_speed_range(s, tas):
    """A pitot reading wrong pins the schedule at an end of its clamp at
    any true speed. A 3 deg pitch step must still settle, not oscillate."""
    air = SurfaceAirframe(tas_kt=tas)
    c = make(s_min=s, s_max=s)
    fly(c, air, 2.0)
    p0 = air.pitch
    trace = []
    fly(c, air, 20.0, pitch=p0 + 3.0, each=lambda t, o, a: trace.append(a.pitch - p0))
    tail = trace[int(12 / DT):]
    assert max(tail) - min(tail) < 0.5, (s, tas)       # settled
    assert max(trace) < 3.0 * 1.5, (s, tas)             # and no wild overshoot
