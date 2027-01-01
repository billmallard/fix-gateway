"""The guidance computer's monitors as alerts (FGCMON, AER-8623;
doc/flight_guidance.md sections 3.1, 4.6, 7.2, 7.3, 9.5 and 9.6).

Each monitor is planted a fault on the stand-in inner loop, through the IL*
keys, with the EFIS's sensors written from the stand-in's airplane by a
writer of their own (``Flight``, test_guidance.py). The verdicts are the keys
CAS raises its lines from: ``APMISTRK``, ``APMISCMP``, ``APLIMIT``; and the
heartbeat ``APHBEAT`` the clutch driver watches.
"""

import math
import os
import re

import pytest

from fixgw.plugins.guidance import monitor
from tests.plugins.guidance import airlag
from tests.plugins.guidance.test_flight_director import WrongBars, wrong_bars_said
from tests.plugins.guidance.test_guidance import CannotClimb, EchoesButWontTurn, Flight
from tests.standin_inner_loop import StandIn


@pytest.fixture
def flight(database, level):
    def make(**kw):
        kw.setdefault("level", level)
        return Flight(database, **kw)
    return make


def verdicts(f):
    return (f.r("APMISTRK"), f.r("APMISCMP"), f.r("APLIMIT"))


class Hardover(StandIn):
    """Flies its targets until ``hard`` is set, then rolls to that bank (or
    pitches to ``pitch_hard``) whatever it is asked: a hardover, or a
    guidance computer whose command is itself wrong."""

    hard = None
    pitch_hard = None

    def _fly(self, dt):
        bank = self.bank
        super()._fly(dt)
        if self.hard is not None:
            roll = self.ROLL_RATE * dt
            self.bank = bank + max(-roll, min(roll, self.hard - bank))
        if self.pitch_hard is not None:
            self.pitch_cmd = self.pitch_hard


# --------------------------------------------------------------------------
# AP MISTRACK (section 7.2), a caution
# --------------------------------------------------------------------------
def test_a_heading_echoed_but_never_flown_raises_ap_mistrack_and_stays_on(flight):
    f = flight(standin=EchoesButWontTurn)
    f.set("HEADBUG", 90.0)
    f.engage()
    assert verdicts(f) == (False, False, False)
    f.press("HDG")
    f.until(lambda: f.r("APMISTRK"), 8.0, "AP MISTRACK")
    # FGCFD's comparison (a 0 deg roll command against the FD law's bank)
    # may say it first, at 3 s; the response check follows at 5 s.
    f.until(lambda: "HDG mistrack: no bank toward the target" in f.gc.status["mistracks"],
            5.0, "the response check's mistrack")
    assert f.r("APENG") is True, "a mistrack never disengages (7.2)"
    assert verdicts(f) == (True, False, False)
    f.press("DISC")
    f.step(0.3)
    assert f.r("APMISTRK") is False, "no mistrack with the autopilot off"



class ServoReversed(StandIn):
    """Commands the right bank and rolls the other way: servo sense reversed
    at installation (FHA AP-2). Its command agrees with the FD law's, so
    only the response check sees it."""

    BANK_GAIN = -1.0
    BANK_FLOWN = -1.0

    def _fly(self, dt):
        super()._fly(dt)
        self.roll_cmd = -self.roll_cmd


def test_a_turn_the_wrong_way_with_the_right_command_raises_ap_mistrack(flight):
    f = flight(standin=ServoReversed)
    f.set("HEADBUG", 90.0)
    f.engage()
    f.press("HDG")
    f.until(lambda: f.r("APMISTRK"), 8.0, "AP MISTRACK")
    assert f.r("APMSG") == "HDG mistrack: turning the wrong way"
    assert not [m for m in f.gc.status["mistracks"] if "FD law" in m], f.gc.status["mistracks"]
    assert f.r("APENG") is True

def test_a_vs_the_airplane_cannot_fly_raises_ap_mistrack(flight):
    f = flight(standin=CannotClimb)
    f.engage()
    f.set("VSSEL", 700)             # in VS (D2), the rate follows VSSEL
    f.until(lambda: f.r("APMISTRK"), 40.0, "AP MISTRACK")
    assert f.r("APMSG").startswith("VS mistrack")
    assert f.r("APENG") is True


def test_ap_mistrack_clears_when_the_airplane_flies_the_target_again(flight):
    f = flight(standin=EchoesButWontTurn)
    f.set("HEADBUG", 90.0)
    f.engage()
    f.press("HDG")
    f.until(lambda: f.r("APMISTRK"), 8.0, "AP MISTRACK")
    f.il.BANK_GAIN = f.il.BANK_FLOWN = 1.0      # the inner loop starts turning
    f.until(lambda: not f.r("APMISTRK"), 5.0, "AP MISTRACK cleared")
    assert f.r("APENG") is True



# A moving target (Bill's ruling on AER-8623, 2026-12-22): in NAV, while the
# target itself is moving, as its intercept does, the turn rules judge it; the
# hold rule (10 deg off for 10 s) only once it has been steady for 10 s. HDG is
# unchanged. X-Plane run xp2: NAV wound its intercept back at about 1 deg/s,
# the airplane followed 9 to 11 deg behind in a bank toward it, and the hold
# rule tripped. NAV is SITLNAV1's, so here the rule is held on monitor.Lateral.
class Laggard(StandIn):
    """Banks half as hard as the stand-in: chasing a target that moves at
    1 deg/s, it settles about 11 deg behind, banked toward it (13 at the
    attitude level at 110 KTAS, where the turn-rate law asks 0.76 deg of bank
    per deg, ILOOP4)."""

    BANK_GAIN = 0.5
    BANK_FLOWN = 0.5


def slide_bug(f, rate_dps, seconds, watch):
    """The pilot turns the heading bug at rate_dps: a target that moves."""
    bug = f.r("HEADBUG")
    for _ in range(int(round(seconds / 0.1))):
        bug = (bug + rate_dps * 0.1) % 360.0
        f.set("HEADBUG", round(bug, 2))
        f.step(0.1)
        watch()


def test_hdg_is_unchanged_a_bug_chased_11_deg_behind_is_still_ap_mistrack(flight):
    f = flight(standin=Laggard)
    f.set("HEADBUG", f.r("HEAD"))
    f.engage()
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 3.0)
    f.step(3.0)
    tripped = []
    slide_bug(f, 1.0, 60.0, lambda: f.r("APMISTRK") and tripped.append(f.r("APMSG")))
    off = [int(m.split()[2]) for m in tripped if re.fullmatch(r"HDG mistrack: \d+ deg off", m)]
    assert off and min(off) > monitor.HOLD_OFF_DEG, tripped[:3]



def test_navs_capture_on_a_lagging_airplane_is_not_ap_mistrack(database):
    """NAV from HDG, 2 nm off the leg, on an airplane that banks half as hard:
    it lags the winding intercept by up to about 16 deg, banked toward it. The
    hold rule alone said "GPS mistrack: 15 deg off"; the ruling says nothing."""
    from tests.plugins.guidance.test_nav import NavFlight, route_two_turns
    f = NavFlight(database, route_two_turns(), start_nm=1.0, offset_nm=2.0, heading=135.0,
                  standin=Laggard)
    f.set("HEADBUG", 135.0)
    f.engage()
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 3.0)
    f.press("NAV")
    tripped = []
    for _ in range(2400):       # 240 s: armed, the capture, the leg
        f.step()
        if f.r("APMISTRK"):
            tripped.append(f.r("APMSG"))
    assert f.r("APLAT") == "GPS"
    assert not tripped, sorted(set(tripped))

def replay_capture(w, moving_ok):
    """xp2's NAV capture, 05:52Z: the intercept target winding from 101 deg
    toward the 45 deg course at 1 deg/s, the track 11 deg behind it, the
    airplane banked 9 deg toward it. The first verdict, or None."""
    t, deg = 0.0, 101.0
    while deg > 56.0:
        t += 0.1
        deg -= 0.1
        w.target(deg, t, moving_ok=moving_ok)
        why = w.check(-9.0, deg + 11.0, t)
        if why:
            return why
    return None


def test_navs_capture_chased_11_deg_behind_is_not_ap_mistrack():
    assert replay_capture(monitor.Lateral(101.0, 25.0, 101.0, 0.0), True) is None


def test_the_same_capture_judged_by_the_hold_rule_was_xp2s_trip():
    assert replay_capture(monitor.Lateral(101.0, 25.0, 101.0, 0.0), False) == ("off", "11 deg off")


def lateral_turn(change, bank_flown, limit=25.0):
    """A heading change of ``change`` deg from track 100, flown at a steady
    ``bank_flown`` toward it for 6 s while the track has not yet closed."""
    w = monitor.Lateral(100.0 + change, limit, 100.0, 0.0)
    why = None
    for i in range(61):
        why = why or w.check(bank_flown, 100.0 + change * 0.1 * i / 60.0, i * 0.1)
    return why


def test_a_10_deg_change_flown_at_the_laws_bank_is_not_ap_mistrack():
    """HDGMON1: the law banks 1 deg per deg, so 10 deg is flown at about 10
    (ATTEXIT1 e4: 9.5 deg toward the bug, then a false mistrack)."""
    assert lateral_turn(10.0, 9.5) is None


def test_a_10_deg_change_flown_at_under_half_the_laws_bank_is_ap_mistrack():
    assert lateral_turn(10.0, 4.0) == ("no bank", "no bank toward the target")


def test_a_10_deg_change_with_no_bank_is_ap_mistrack():
    assert lateral_turn(10.0, 0.0) == ("no bank", "no bank toward the target")


def test_a_large_change_still_wants_half_the_limit():
    """60 deg: the law commands the 25 deg limit, so 12.5 is the floor, as before."""
    assert lateral_turn(60.0, 12.0) == ("no bank", "no bank toward the target")
    assert lateral_turn(60.0, 13.0) is None


def test_a_left_change_is_judged_the_same_way():
    assert lateral_turn(-10.0, -9.5) is None
    assert lateral_turn(-10.0, 9.5) == ("wrong", "turning the wrong way")


def test_a_moving_target_with_no_bank_toward_it_is_ap_mistrack():
    w = monitor.Lateral(90.0, 25.0, 90.0, 0.0)
    t, deg, why = 0.0, 90.0, None
    while why is None and t < 30.0:
        t += 0.1
        deg += 0.1                  # moving at 1 deg/s; the airplane wings level
        w.target(deg, t, moving_ok=True)
        why = w.check(0.0, 90.0, t)
    assert why == ("no bank", "no bank toward the target")
    assert t < 5.0 + monitor.HOLD_NEAR_DEG + 1.0, t


def test_a_moving_target_with_the_bank_away_from_it_is_ap_mistrack():
    w = monitor.Lateral(90.0, 25.0, 90.0, 0.0)
    t, deg, why = 0.0, 90.0, None
    while why is None and t < 30.0:
        t += 0.1
        deg += 0.1
        w.target(deg, t, moving_ok=True)
        why = w.check(-8.0, 90.0, t)    # banked left, the target moving right
    assert why == ("wrong", "turning the wrong way")


def test_the_hold_rule_applies_once_the_target_has_been_steady_10_s():
    w = monitor.Lateral(90.0, 25.0, 90.0, 0.0)
    t, deg = 0.0, 90.0
    while t < 20.0:                 # moving: 20 deg, chased 11 deg behind
        t += 0.1
        deg += 0.1
        w.target(deg, t, moving_ok=True)
        assert w.check(8.0, deg - 11.0, t) is None
    stopped, why = t, None
    while why is None and t < stopped + 40.0:
        t += 0.1
        w.target(deg, t)            # steady now, and still 11 deg off
        why = w.check(8.0, deg - 11.0, t)
    assert why == ("off", "11 deg off")
    # steady from its last 2 deg step, up to 2 s before it stopped at 1 deg/s
    settle = monitor.TARGET_MOVE_DEG / 1.0
    assert t - stopped >= monitor.TARGET_STEADY_S + monitor.HOLD_OFF_S - settle - 0.5, t - stopped


def test_the_inner_loops_command_far_from_the_fd_law_raises_ap_mistrack(flight, level):
    """FGCFD's comparison (section 7.2's last row) is a mistrack, so it is
    AP MISTRACK on CAS while it holds (section 9.6), and the autopilot stays on."""
    f = flight(standin=WrongBars)
    f.engage()
    f.until(lambda: f.r("APMISTRK"), 6.0, "AP MISTRACK")
    assert wrong_bars_said(level)(f.r("APMSG")), f.r("APMSG")
    assert f.r("APENG") is True
    f.il.__class__ = StandIn        # the bars agree again
    f.until(lambda: not f.r("APMISTRK"), 3.0, "AP MISTRACK cleared")

class StopsEchoing(StandIn):
    """Takes and flies every target, then, once ``mute`` is set, stops
    echoing the lateral one on ILLAT while staying engaged."""

    mute = False

    def publish(self):
        super().publish()
        if self.enabled and self.mute:
            self.parent.db_write("ILLAT", "")


def test_a_target_the_inner_loop_stops_echoing_while_engaged_is_ap_mistrack(flight):
    f = flight(standin=StopsEchoing)
    f.engage()
    f.step(3.0)
    assert verdicts(f) == (False, False, False)
    f.il.mute = True
    f.until(lambda: f.r("APMISTRK"), 8.0, "AP MISTRACK")
    assert f.r("APMSG").endswith("mistrack: target not echoed")
    assert f.r("APENG") is True, "a mistrack never disengages (7.1)"
    f.il.mute = False
    f.until(lambda: not f.r("APMISTRK"), 5.0, "AP MISTRACK cleared")


# --------------------------------------------------------------------------
# Monitor lost (section 7.3): AP MISTRACK, and the autopilot stays on
# --------------------------------------------------------------------------
def test_a_lost_efis_input_raises_ap_mistrack_and_keeps_the_heartbeat(flight, database):
    f = flight()
    f.engage()
    f.sensors = False
    database.get_raw_item("ROLL").timestamp -= 5.0
    beat = f.r("APHBEAT")
    f.step(0.5)
    assert f.r("APENG") is True
    assert f.r("APMSG") == "Monitor lost: ROLL"
    assert f.r("APMISTRK") is True
    assert f.r("APHBEAT") == beat + 5, "the monitors ran and said so (7.3)"


def test_the_inner_loops_own_attitude_lost_is_monitor_lost(flight, database):
    f = flight()
    f.engage()
    database.get_raw_item("ILAROLL").timestamp -= 5.0
    f.gc.tick()
    assert f.r("APENG") is True
    assert f.r("APMSG") == "Monitor lost: ILAROLL"
    assert f.r("APMISTRK") is True
    assert f.r("APMISCMP") is False, "nothing to compare is not a miscompare"


# --------------------------------------------------------------------------
# AP MISCOMPARE (sections 9.6 item 2 and 3.1), a warning
# --------------------------------------------------------------------------
def test_the_inner_loops_bank_5_deg_off_the_efis_for_2_s_is_ap_miscompare(flight):
    f = flight()
    f.engage()
    f.il.att_error = (6.0, 0.0)
    f.step(monitor.MISCOMPARE_S - 0.3)
    assert f.r("APMISCMP") is False, "not before 2 s"
    f.until(lambda: f.r("APMISCMP"), 1.0, "AP MISCOMPARE")
    assert f.r("APMSG") == "AP MISCOMPARE: bank 0 deg, inner loop 6"
    assert f.r("APENG") is True, "a miscompare never disengages"
    f.il.att_error = (0.0, 0.0)
    f.step(0.3)
    assert f.r("APMISCMP") is False


def test_a_bank_difference_under_5_deg_is_not_a_miscompare(flight):
    f = flight()
    f.engage()
    f.il.att_error = (4.5, 4.5)
    f.step(5.0)
    assert verdicts(f) == (False, False, False)


def test_the_inner_loops_pitch_off_the_efis_is_ap_miscompare(flight):
    f = flight()
    f.engage()
    f.il.att_error = (0.0, -7.0)
    f.until(lambda: f.r("APMISCMP"), 3.0, "AP MISCOMPARE")
    assert f.r("APMSG") == "AP MISCOMPARE: pitch 0 deg, inner loop -7"


def test_an_altitude_datum_drifted_100_ft_is_ap_miscompare(flight):
    f = flight()
    f.engage()
    f.il.datum_drift = 90.0
    f.step(3.0)
    assert f.r("APMISCMP") is False
    f.il.datum_drift = 140.0
    f.until(lambda: f.r("APMISCMP"), 3.0, "AP MISCOMPARE")
    assert f.r("APMSG") == "AP MISCOMPARE: altitude datum 140 ft"
    assert f.r("APENG") is True


# --------------------------------------------------------------------------
# AP LIMIT (section 9.6 item 3), a warning: disengage, heartbeat stopped
# --------------------------------------------------------------------------
def toward_the_bug(f):
    """Engaged in HDG toward a bug 120 deg right: a hardover to the right
    then rolls toward the target, so the envelope monitor, and not an
    attitude-level provider's lateral bound (9.11), is what releases it."""
    f.set("HEADBUG", 120.0)
    f.engage()
    f.press("HDG")
    f.until(lambda: f.r("APLAT") == "HDG", 3.0, "HDG")


def test_a_hardover_past_the_limit_for_2_s_is_ap_limit(flight):
    f = flight(standin=Hardover)
    toward_the_bug(f)
    f.il.hard = 50.0
    f.until(lambda: f.il.bank > 35.0, 10.0, "past 35 deg")
    f.step(monitor.ENVELOPE_S - 0.3)
    assert f.r("APENG") is True, "not before 2 s"
    f.until(lambda: not f.r("APENG"), 1.0, "AP LIMIT")
    assert f.r("APLIMIT") is True
    assert f.r("APDISCSRC") == "AUTO" and f.r("APDISC") is True
    assert f.r("APMSG").startswith("AP LIMIT: bank ")
    assert f.lines[-1].endswith("DISENG")


def test_ap_limit_stops_the_heartbeat_until_the_disconnect_is_acknowledged(flight):
    f = flight(standin=Hardover)
    toward_the_bug(f)
    beat = f.r("APHBEAT")
    f.step(1.0)
    assert f.r("APHBEAT") == beat + 10, "bumped once a cycle, at 10 Hz"
    f.il.hard = 50.0
    f.until(lambda: f.r("APLIMIT"), 15.0, "AP LIMIT")
    beat = f.r("APHBEAT")
    f.step(2.0)
    assert f.r("APHBEAT") == beat, "stopped: the clutch driver drops power (9.5)"
    assert f.r("APLIMIT") is True, "held until acknowledged"
    f.press("DISC")
    f.step(0.5)
    assert f.r("APLIMIT") is False
    assert f.r("APHBEAT") > beat


def test_a_pitch_outside_20_deg_for_2_s_is_ap_limit(flight):
    f = flight(standin=Hardover)
    f.engage()
    f.il.pitch_hard = 24.0
    f.until(lambda: f.r("APLIMIT"), 3.0, "AP LIMIT")
    assert f.r("APENG") is False
    assert f.r("APMSG") == "AP LIMIT: bank 0 deg, pitch 24 deg"


def test_a_bank_inside_the_limit_plus_10_is_not_ap_limit(flight):
    f = flight(standin=Hardover)
    toward_the_bug(f)
    f.il.hard = 34.0
    f.step(8.0)
    assert f.r("APENG") is True and f.r("APLIMIT") is False


# --------------------------------------------------------------------------
# Recovering (section 4.6): the trend, not the limit
# --------------------------------------------------------------------------
def test_lvl_from_60_deg_is_not_disengaged_mid_recovery(flight):
    f = flight()
    f.il.bank = 60.0
    f.write_sensors()
    f.write_sensors()
    f.press("LVL")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    f.until(lambda: abs(f.il.bank) < 3.0, 20.0, "level")
    assert f.r("APENG") is True and f.r("APLIMIT") is False


def test_ap_engaged_at_40_deg_rolling_out_slowly_is_not_ap_limit(flight):
    f = flight()
    f.il.ROLL_RATE = 2.0            # 40 to 35 deg takes 2.5 s
    f.il.bank = 40.0
    f.write_sensors()
    f.write_sensors()
    f.engage()
    f.until(lambda: abs(f.il.bank) < 3.0, 30.0, "level")
    assert f.r("APENG") is True and f.r("APLIMIT") is False


class Diverges(StandIn):
    """Takes LVL and rolls further over, 2 deg/s, whatever it is asked."""

    def _fly(self, dt):
        bank = self.bank
        super()._fly(dt)
        self.bank = bank + 2.0 * dt * (1 if bank > 0 else -1)


def test_lvl_whose_recovery_diverges_is_ap_limit(flight):
    f = flight(standin=Diverges)
    f.il.bank = 45.0
    f.write_sensors()
    f.write_sensors()
    f.press("LVL")
    f.until(lambda: f.r("APLIMIT"), 6.0, "AP LIMIT")
    assert f.r("APENG") is False
    assert f.r("APMSG").startswith("AP LIMIT: recovery diverging")


class RollsSlowly(StandIn):
    """Rolls no faster than 1 deg/s, at either level."""

    def _fly(self, dt):
        bank = self.bank
        super()._fly(dt)
        self.bank = bank + max(-dt, min(dt, self.bank - bank))


def test_lvl_that_is_not_inside_the_envelope_in_10_s_is_ap_limit(flight):
    f = flight(standin=RollsSlowly)  # 55 to 35 deg takes 20 s
    f.il.bank = 55.0
    f.write_sensors()
    f.write_sensors()
    f.press("LVL")
    f.until(lambda: f.r("APENG"), 3.0, "engaged")
    f.step(monitor.RECOVER_S - 1.0)
    assert f.r("APENG") is True
    f.until(lambda: f.r("APLIMIT"), 2.0, "AP LIMIT")
    assert f.r("APMSG").startswith("AP LIMIT: not recovered in 10 s")


# --------------------------------------------------------------------------
# The heartbeat (section 9.5)
# --------------------------------------------------------------------------
def test_the_heartbeat_stops_when_the_cycle_does_not_run_as_leader(flight):
    f = flight()
    beat = f.r("APHBEAT")
    f.gc.parent.quorum.leader = False
    try:
        f.step(1.0)
        assert f.r("APHBEAT") == beat
    finally:
        f.gc.parent.quorum.leader = True
    f.step(0.3)
    assert f.r("APHBEAT") == beat + 3


def test_the_heartbeat_starts_above_the_count_on_the_bus(flight, database):
    f = flight()
    database.write("APHBEAT", 5000)
    f.gc.hbeat = None               # as a restarted plugin
    f.step(0.1)
    assert f.r("APHBEAT") == 5001


def test_the_guidance_computer_writes_every_monitor_key(flight, database):
    f = flight()
    f.engage()
    f.step(0.6)
    for key in ("APMISTRK", "APMISCMP", "APLIMIT", "APHBEAT"):
        assert database.get_raw_item(key).writers == ["guidance"], key


# --------------------------------------------------------------------------
# End to end: the CAS window's lines, from the shipped catalogue
# --------------------------------------------------------------------------
def test_planted_faults_reach_the_cas_window_at_their_levels(flight, database):
    from tests.plugins.cas.test_cas import lines, make, past_test, step

    f = flight(standin=Hardover)
    cas = make(database)
    past_test(cas, database)

    def cas_step():
        f.step()
        step(cas, 0.1)

    toward_the_bug(f)
    f.il.att_error = (8.0, 0.0)
    for _ in range(30):
        cas_step()
    assert (3, False, "APMISCMP", "AP MISCOMPARE") in lines(database)
    f.il.att_error = (0.0, 0.0)
    f.il.hard = 50.0
    for _ in range(150):
        cas_step()
    assert (3, False, "APLIMIT", "AP LIMIT") in lines(database)
    assert f.r("APENG") is False


# --------------------------------------------------------------------------
# ATTLAW2: the air-data response check (doc/own_inner_loop.md section 4)
# --------------------------------------------------------------------------
def fly_air(check, seconds, vs, at=0.0, **ref):
    """``vs`` and each reference (``geo``, fpm; ``anorm``, g) functions of
    the time; the first loss's text and time, or (None, None)."""
    for i in range(int(round(seconds / 0.1))):
        t = at + i * 0.1
        why = check.check(vs(t), t, **{k: f(t) for k, f in ref.items()})
        if why:
            return why, t
    return None, None


def test_a_frozen_static_is_caught_against_the_flight_path():
    from fixgw.plugins.guidance.monitor import AirData
    # Descending at -500 fpm; at 20 s the static freezes: VS 0, while the
    # law's chase steepens the real descent at 100 fpm/s.
    real = lambda t: -500.0 - (100.0 * (t - 20.0) if t > 20.0 else 0.0)      # noqa: E731
    vs = lambda t: -500.0 if t < 20.0 else 0.0                               # noqa: E731
    why, t = fly_air(AirData(at=0.0), 40.0, vs, geo=real)
    assert why is not None and "flight path" in why
    assert 20.0 < t < 23.0, t


def test_a_frozen_static_is_caught_against_the_accelerometer():
    from fixgw.plugins.guidance.monitor import AirData
    # The same, with the chase as 0.05 g of pull downward from 20 s.
    anorm = lambda t: 1.0 if t < 20.0 else 0.95                              # noqa: E731
    vs = lambda t: -500.0 if t < 20.0 else 0.0                               # noqa: E731
    why, t = fly_air(AirData(at=0.0), 40.0, vs, anorm=anorm)
    assert why is not None and "accelerometer" in why
    assert 20.0 < t < 26.0, t


def test_a_vs_the_reference_agrees_with_is_not_air_data_lost():
    from fixgw.plugins.guidance.monitor import AirData
    # A 0.25 g push from +1,000 fpm to level, the VSI 1 s behind; then
    # 30 s of level flight on an accelerometer 0.02 g off.
    def real(t):
        return max(0.0, 1000.0 - 482.0 * max(0.0, t - 5.0))
    lagged = [1000.0]

    def vsi(t):
        lagged[0] += (real(t) - lagged[0]) * 0.1 / 1.1
        return lagged[0]
    assert fly_air(AirData(at=0.0), 40.0, vsi, geo=real) == (None, None)
    accel = lambda t: 1.02 + (-0.25 if 5.0 <= t < 7.07 else 0.0)             # noqa: E731
    lagged[0] = 1000.0
    assert fly_air(AirData(at=0.0), 40.0, vsi, anorm=accel) == (None, None)


def test_with_no_reference_there_is_no_check():
    from fixgw.plugins.guidance.monitor import AirData
    check = AirData(at=0.0)
    assert fly_air(check, 30.0, lambda t: 0.0 if t > 10 else -500.0) == (None, None)
    assert check.source is None


# --------------------------------------------------------------------------
# AIRLAG1: the reference starts on the indicator (fix-gateway#832)
# --------------------------------------------------------------------------
F3_CSV = os.path.join(os.path.dirname(__file__), "data", "nopt1_f3_vsi.csv")


def f3_rows():
    """NOPT1 f3's first 120 s after the air start: (t, vs_ind, path)."""
    with open(F3_CSV) as f:
        rows = [line.split(",") for line in f if line[0].isdigit()]
    return [(float(t), float(v), float(p)) for t, v, p in rows]


def test_nopt1_f3s_air_start_is_not_air_data_lost_from_any_start():
    """Every counted NOPT1 flight disconnected "Air data lost" in LVL's
    recovery from the air start with true air data. Started on the flight
    path with no rate, the check read X-Plane's VSI, 680 fpm off the path
    as it unpaused, as a disagreement: replayed from a start each second
    of f3's 10 minutes, 5 of 641 starts tripped, all in that transient.
    Started on the indicator's reading, none do."""
    from fixgw.plugins.guidance.monitor import AirData
    rows = f3_rows()
    assert rows[0][1] - rows[0][2] > 600, "the VSI off the path at the unpause"
    tripped = []
    for start in [i * 0.5 for i in range(121)]:
        check = None
        for t, vsi, path in rows:
            if t < start or t > start + 30.0:
                continue
            check = check or AirData(at=t)
            why = check.check(vsi, t, geo=path)
            if why:
                tripped.append((start, t, why))
                break
    assert not tripped, tripped


@pytest.mark.parametrize("ref", ("path", "ANORM"))
@pytest.mark.parametrize("vs_of_t", (airlag.pushover, airlag.pull), ids=("pushover", "pull"))
def test_an_engage_in_a_pushover_or_a_pull_is_not_air_data_lost_from_any_start(ref, vs_of_t):
    """ILOOP3's rehearsal: an engage in a 750 fpm/s pushover tripped from any
    start 1 to 3.5 s into it, the VSI a 1 s lag; and LVL's 0.5 g pull from
    3,000 fpm down. Started on the indicator, none trip; on ``ANORM``, whose
    integral has no level to start from, no window starts in the first
    ``AIR_SETTLE_S``."""
    from fixgw.plugins.guidance.monitor import AirData
    rows = airlag.sensors(airlag.manoeuvre(vs_of_t), lag=1.0)
    tripped = [(s / 4.0, airlag.judge(AirData, rows, s / 4.0, ref))
               for s in range(28, 72)]
    assert not [x for x in tripped if x[1]], [x for x in tripped if x[1]]


@pytest.mark.parametrize("ref, within", (("path", 6.0 + 1e-6), ("ANORM", 12.6 + 1e-6)))
def test_a_static_frozen_before_the_engage_is_still_caught(ref, within):
    """Frozen at the engage, VS 0 while the law's chase steepens the descent
    from -500 fpm at 100 fpm/s: on the flight path as soon as before (6.0
    s); on ``ANORM`` ``AIR_SETTLE_S`` later (9.4 s before)."""
    from fixgw.plugins.guidance.monitor import AIR_SETTLE_S, AirData
    assert AIR_SETTLE_S == 3.0
    real = lambda t: -500.0 - 100.0 * t                                      # noqa: E731
    ref_of_t = dict(geo=real) if ref == "path" else dict(anorm=lambda t: 0.95)
    why, t = fly_air(AirData(at=0.0), 40.0, lambda t: 0.0, **ref_of_t)
    assert why is not None and t <= within, (why, t)


TAKEOFFS = {
    "5.5 kt/s": dict(),
    "6 kt/s, 2 deg on the ground": dict(accel_kts=6.0, ground_pitch=2.0),
    "5 kt/s, a 10 deg climb": dict(accel_kts=5.0, climb_deg=10.0),
}
GO_AROUNDS = {
    "1.5 m/s/s to 5 deg": dict(),
    "2 m/s/s from -4 to 7 deg": dict(path0=-4.0, climb_deg=7.0, accel=2.0),
}


@pytest.mark.parametrize("lag", (1.0, 2.0, 3.0))
def test_a_takeoff_and_a_go_around_on_anorm_and_along_are_not_air_data_lost(lag):
    """Safety and Compliance on #826: FDAIR1 runs the check with the flight
    director alone, in phases the autopilot's never ran in, with no ground
    or phase gate. On ``ANORM`` alone the acceleration along the body is
    left out: ``sin(pitch)`` times it, 0.03 to 0.06 g in a climb-out or a
    go-around against the 0.02 g allowed, and with a 3 s VSI each takeoff
    here tripped from a start on the roll. With ``ALONG`` the vertical
    acceleration is taken with the ball centred (the phases are wings
    level), and from a start each 0.5 s none trip with the VSI 1 to 3 s
    behind."""
    from fixgw.plugins.guidance.monitor import AirData
    phases = [airlag.takeoff(**kw) for kw in TAKEOFFS.values()]
    phases += [airlag.go_around(**kw) for kw in GO_AROUNDS.values()]
    for name, prof in zip(list(TAKEOFFS) + list(GO_AROUNDS), phases):
        rows = airlag.sensors(prof, lag)
        for s in range(0, 60):
            assert airlag.judge(AirData, rows, s / 2.0, "ANORM") is None, (name, lag, s / 2.0)


def test_a_takeoff_and_a_go_around_on_anorm_alone_with_a_1_s_vsi_are_not_air_data_lost():
    """Without ``ALONG``, the takeoffs and the 1.5 m/s/s go-around keep the
    check with the VSI 1 s behind, from a start each 0.5 s."""
    from fixgw.plugins.guidance.monitor import AirData
    for name, prof in [(n, airlag.takeoff(**kw)) for n, kw in TAKEOFFS.items()] + [
            ("go-around", airlag.go_around())]:
        rows = airlag.sensors(prof, 1.0)
        for s in range(0, 60):
            got = airlag.judge(AirData, rows, s / 2.0, "ANORM", use_along=False)
            assert got is None, (name, s / 2.0, got)


def test_along_at_sin_pitch_is_the_anorm_alone_form():
    """``ALONG`` reads ``sin(pitch)`` with no acceleration along the body:
    the two forms of the vertical acceleration are then the same."""
    from fixgw.plugins.guidance.monitor import AirData
    a, b = AirData(at=0.0), AirData(at=0.0)
    for i in range(300):
        t, pitch, roll, n = i * 0.1, 8.0 * math.sin(i / 40.0), 20.0 * math.sin(i / 25.0), 1.1
        a.check(0.0, t, anorm=n, roll=roll, pitch=pitch)
        b.check(0.0, t, anorm=n, roll=roll, pitch=pitch, along=math.sin(math.radians(pitch)))
        assert abs(a.ref - b.ref) < 1e-6


def trimmed(kick, rate, at, lag, ref, hold=3.0, seconds=40.0):
    """The SR22 model held by its servos at 140 KTAS, level, engaged at 0;
    from ``at`` the pilot's pitch trim drives the pitch ``kick`` deg off the
    held command at ``rate`` deg/s, holds it ``hold`` s, and the servo takes
    it back. The VSI ``lag`` s behind. The first loss, or None."""
    from fixgw.plugins.guidance.monitor import AirData
    from tests.sr22_model import Airframe
    air = Airframe(tas_kt=140.0, vs_fpm=0.0)
    p0, check, vsi, t = air.pitch, AirData(at=0.0), air.vs_fpm, 0.0
    off_at = at + abs(kick) / rate
    prev = (air.v * math.cos(air.gamma), air.v * math.sin(air.gamma))
    while t < seconds:
        if at <= t < off_at:
            air.pitch += math.copysign(rate, kick) * 0.1
        air.command(air.pitch if at <= t < off_at + hold else p0, 0.0)
        air.step(0.1)
        t += 0.1
        vx, vz = air.v * math.cos(air.gamma), air.v * math.sin(air.gamma)
        ax, az = (vx - prev[0]) / 0.1, (vz - prev[1]) / 0.1
        prev = (vx, vz)
        vsi += (air.vs_fpm - vsi) * (1.0 - math.exp(-0.1 / lag))
        th = math.radians(air.pitch)
        n = (-ax * math.sin(th) + (az + airlag.G) * math.cos(th)) / airlag.G
        why = (check.check(vsi, t, geo=air.vs_fpm) if ref == "path"
               else check.check(vsi, t, anorm=n, pitch=air.pitch))
        if why:
            return t, why
    return None


@pytest.mark.parametrize("ref", ("path", "ANORM"))
def test_a_pilots_pitch_trim_engaged_is_not_air_data_lost(ref):
    """Bill flying the bench, 2026-12-29: pitch trim moved with the autopilot
    engaged released "Air data lost" by the provider's check. Settled 20 s
    and 2 s after the engage, nose up and nose down, 3 and 6 deg at 2 and 6
    deg/s (to 1,500 fpm of change), with the VSI 1 or 1.5 s behind (X-Plane's
    measures 0.9 to 1.1 s in NOPT1 f3): none trip. With a 2 s VSI the 6 deg
    kick at 6 deg/s trips, and with 3 s the 3 deg ones: an indicator that
    slow is past the 1 s of rate allowed at each end of a window."""
    for lag in (1.0, 1.5):
        for at in (2.0, 20.0):
            for kick in (3.0, -3.0, 6.0, -6.0):
                for rate in (2.0, 6.0):
                    got = trimmed(kick, rate, at, lag, ref)
                    assert got is None, (lag, at, kick, rate, got)
