# FUELC3 (AER-8045, fix-gateway#479): the fuel computer's rules, with no
# database, on a clock the test owns.  doc/fuel_computer.md is the spec; each
# test names the section 10 line it covers.
import pytest

from fixgw.plugins.fuel.computer import GAP, RESTORED, SET, Computer

RUN = [(2400.0, True)]
STOPPED = [(0.0, True)]
TACHS_OK = [(True, True)]


def flow_for(c, t0, seconds, gph, step=0.5, tach=RUN):
    """Samples every `step` s from t0 for `seconds`, the tach read beside
    each.  Returns the time after the last one."""
    t = t0
    end = t0 + seconds
    while t <= end + 1e-9:
        c.flow(t, gph, True)
        c.tach(t, tach)
        t += step
    return t - step


def computer(**kw):
    return Computer(start_rpm=500, tol_s=2.0, stop_s=10.0, **kw)


def ok(c, line, **kw):
    kw.setdefault("tachs", TACHS_OK)
    ack, msg, entry = c.command(line, **kw)
    assert ack > 0, (line, msg)
    return msg, entry


def refused(c, line, **kw):
    kw.setdefault("tachs", TACHS_OK)
    ack, msg, entry = c.command(line, **kw)
    assert ack < 0 and entry is None, (line, msg)
    return msg


# ---- the integrator ----------------------------------------------------
def test_an_hour_at_ten_gph_is_ten_gallons():
    c = computer()
    flow_for(c, 0.0, 3600.0, 10.0)
    assert c.used == pytest.approx(10.0)
    assert c.status == 0


def test_the_trapezoid_follows_a_ramp():
    c = computer()
    c.flow(0.0, 0.0, True)
    c.flow(2.0, 36.0, True)      # 0 to 36 gal/hr over 2 s: 18 gal/hr mean
    assert c.used == pytest.approx(18.0 * 2.0 / 3600.0)


# Section 10: a 5 s flow silence sets GAP and adds nothing.
def test_a_five_second_silence_sets_gap_and_adds_nothing():
    c = computer()
    t = flow_for(c, 0.0, 60.0, 12.0)
    before = c.used
    c.check_gap(t + 2.0)
    assert not c.status & GAP           # within tol: not yet a gap
    c.check_gap(t + 3.0)
    assert c.status & GAP and c.run_gap
    c.flow(t + 5.0, 12.0, True)          # back, 5 s after the last sample
    assert c.used == before
    c.flow(t + 5.5, 12.0, True)          # and counting again
    assert c.used == pytest.approx(before + 12.0 * 0.5 / 3600.0)


def test_a_late_sample_is_a_gap_even_before_the_clock_notices():
    c = computer()
    c.flow(0.0, 10.0, True)
    c.flow(5.0, 10.0, True)
    assert c.used == 0.0 and c.status & GAP


def test_a_stale_end_is_not_integrated():
    c = computer()
    c.flow(0.0, 10.0, True)
    c.flow(1.0, 10.0, False)
    c.flow(2.0, 10.0, True)
    assert c.used == 0.0


# ---- the engine run ----------------------------------------------------
# Section 10: idle flow at 0 in a descent does not end the run.
def test_idle_flow_at_zero_in_a_descent_does_not_end_the_run():
    c = computer()
    t = flow_for(c, 0.0, 600.0, 10.0)
    burn = c.run_burn
    t = flow_for(c, t + 0.5, 120.0, 0.0, tach=[(1100.0, True)])
    # Only the trapezoid from 10 down to 0 is added; the run holds R.
    assert c.running is True and c.run_burn == pytest.approx(burn + 5.0 * 0.5 / 3600.0)


# Section 10: TACHe fail for 15 s mid-run does not end the run.
def test_a_failed_tach_for_fifteen_seconds_does_not_end_the_run():
    c = computer()
    t = flow_for(c, 0.0, 600.0, 10.0)
    burn = c.run_burn
    # A failed tach reads 0: not fresh, so it is not a stop.
    flow_for(c, t + 0.5, 15.0, 10.0, tach=[(0.0, False)])
    assert c.running is True
    assert c.run_burn == pytest.approx(burn + 10.0 * 15.0 / 3600.0, rel=1e-3)


def test_a_stop_lasting_ten_seconds_ends_the_run_and_resets_r():
    c = computer()
    t = flow_for(c, 0.0, 600.0, 10.0)
    t = flow_for(c, t + 0.5, 9.0, 0.0, tach=STOPPED)
    assert c.running is True
    flow_for(c, t + 0.5, 2.0, 0.0, tach=STOPPED)
    assert c.running is False and c.run_burn == 0.0 and not c.run_gap


def test_a_stale_reading_during_a_stop_restarts_the_ten_seconds():
    c = computer()
    t = flow_for(c, 0.0, 60.0, 10.0)
    t = flow_for(c, t + 0.5, 8.0, 0.0, tach=STOPPED)
    c.tach(t + 0.5, [(0.0, False)])
    t = flow_for(c, t + 1.0, 8.0, 0.0, tach=STOPPED)
    assert c.running is True


# Section 10: a twin with one engine shut down stays in one run.
def test_a_twin_with_one_engine_shut_down_stays_in_one_run():
    c = computer()
    both = [(2400.0, True), (2400.0, True)]
    one = [(2400.0, True), (0.0, True)]
    t = flow_for(c, 0.0, 600.0, 20.0, tach=both)
    t = flow_for(c, t + 0.5, 600.0, 10.0, tach=one)
    t = flow_for(c, t + 0.5, 60.0, 20.0, tach=both)     # restarted: the same run
    assert c.running is True
    assert c.run_burn == pytest.approx((20.0 * 600 + 10.0 * 600 + 20.0 * 60) / 3600.0, rel=1e-3)


def test_a_twin_with_one_engine_down_and_the_others_tach_failed_holds_the_run():
    c = computer()
    t = flow_for(c, 0.0, 60.0, 20.0, tach=[(2400.0, True), (2400.0, True)])
    # Engine 1 shut down in flight; engine 2 runs on with its tach failed.
    flow_for(c, t + 0.5, 15.0, 10.0, tach=[(0.0, True), (0.0, False)])
    assert c.running is True


def test_priming_before_the_start_is_in_r():
    c = computer()
    t = flow_for(c, 0.0, 30.0, 6.0, tach=STOPPED)      # boost pump, engine stopped
    assert c.running is False
    flow_for(c, t + 0.5, 60.0, 10.0)
    assert c.running is True
    assert c.run_burn == pytest.approx((6.0 * 30 + 10.0 * 60) / 3600.0, rel=1e-2)


# ---- the verbs -----------------------------------------------------------
def test_full_sets_the_capacity_and_resets_used():
    c = computer()
    flow_for(c, 0.0, 360.0, 10.0)
    msg, entry = ok(c, "1 FULL", capacity=48.0)
    assert c.load == 48.0 and c.used == 0.0 and c.status == SET
    assert entry == {"verb": "FULL", "start": False, "used": pytest.approx(1.0),
                     "load": 48.0, "usable": True}
    assert msg == "FULL 48.0"


# Section 10: FULL is refused with a Max unset.
def test_full_is_refused_with_a_max_unset():
    c = computer()
    assert refused(c, "1 FULL", capacity=None) == "TANK MAX UNSET"
    assert c.load is None


def test_tabs_needs_tabs_gal():
    assert refused(computer(), "1 TABS") == "TABS NOT CONFIGURED"
    c = computer(tabs_gal=30.0)
    ok(c, "1 TABS")
    assert c.load == 30.0


def test_set_is_bounded_by_full():
    c = computer()
    assert refused(c, "1 SET -1", capacity=48.0) == "RANGE"
    assert refused(c, "2 SET 48.5", capacity=48.0) == "RANGE"
    ok(c, "3 SET 48", capacity=48.0)
    assert c.load == 48.0


# Section 10: TANKS is refused on an old FUELQT (the plugin passes None).
def test_tanks_takes_fuelqt_and_is_refused_without_it():
    c = computer()
    assert refused(c, "1 TANKS", tanks=None) == "TANKS INVALID"
    ok(c, "2 TANKS", tanks=31.5)
    assert c.load == 31.5


# Section 10: after burning 20 of a 50 gal FULL, ADD 15 is accepted and
# FUELREM reads 45.
def test_add_after_burning_twenty_of_fifty():
    c = computer()
    ok(c, "1 FULL", capacity=50.0)
    flow_for(c, 0.0, 7200.0, 10.0)
    assert c.used == pytest.approx(20.0)
    assert refused(c, "2 ADD 20.1", capacity=50.0) == "OVER CAPACITY"
    msg, entry = ok(c, "3 ADD 15", capacity=50.0)
    assert c.remaining()[0] == pytest.approx(45.0)
    assert c.used == pytest.approx(20.0) and c.status == SET     # nothing discarded
    assert entry["verb"] == "ADD" and entry["load"] == pytest.approx(65.0)


def test_add_is_refused_with_no_load_or_restored():
    c = computer()
    assert refused(c, "1 ADD 5") == "NO LOAD"
    c.restore({"used": 1.0, "load": 40.0, "status": SET, "run_burn": 0.0,
               "run_gap": False, "running": False})
    assert refused(c, "2 ADD 5") == "RESTORED: SAME OR NEW LOAD"


def test_same_clears_restored_and_gap_and_keeps_the_numbers():
    c = computer()
    assert refused(c, "1 SAME") == "NO LOAD"
    c.restore({"used": 3.0, "load": 40.0, "status": SET | GAP, "run_burn": 0.0,
               "run_gap": False, "running": False})
    assert c.status == SET | RESTORED | GAP
    ok(c, "2 SAME")
    assert c.status == SET and c.used == 3.0 and c.load == 40.0


# Section 10: FUELCMD with a token the verb does not consume, and with
# @START on TANKS, ADD or SAME, is refused PARSE.
@pytest.mark.parametrize("line", [
    "14 FULL 30", "14 TABS 2", "14 SET", "14 SET 30 31", "14 ADD", "14 TANKS now",
    "14 SAME please", "14 SET 30 @START @START", "14 SET @START 30", "14 SET thirty",
    "14 SET nan", "14 FULL @NOW", "14 TANKS @START", "14 ADD 5 @START", "14 SAME @START",
])
def test_a_token_the_verb_does_not_consume_is_refused_parse(line):
    c = computer(tabs_gal=30.0)
    ok(c, "1 FULL", capacity=48.0)
    before = (c.load, c.used, c.status)
    assert refused(c, line, capacity=48.0, tanks=20.0) == "PARSE"
    assert (c.load, c.used, c.status) == before


def test_an_unparseable_line_acks_minus_one():
    assert computer().command("FULL")[:2] == (-1, "PARSE")
    assert computer().command("x FULL")[:2] == (-1, "PARSE")
    assert computer().command("7 DRAIN")[:2] == (-7, "UNKNOWN VERB")


def test_the_verb_and_modifier_are_read_in_any_case():
    c = computer()
    flow_for(c, 0.0, 60.0, 10.0)
    ok(c, "1 full @start", capacity=48.0)
    assert c.used == pytest.approx(c.run_burn)


# ---- @START (section 3) --------------------------------------------------
# Section 10: FULL @START an hour into a run reads FULL minus the run's burn.
def test_full_at_start_an_hour_into_a_run():
    c = computer()
    t = flow_for(c, 0.0, 60.0, 4.0, tach=STOPPED)      # priming, taxi-out not yet
    t = flow_for(c, t + 0.5, 3600.0, 9.5)
    burn = c.run_burn
    assert burn == pytest.approx((4.0 * 60 + 9.5 * 3600) / 3600.0, rel=1e-3)
    msg, entry = ok(c, "14 FULL @START", capacity=48.0)
    assert c.used == pytest.approx(burn)
    assert c.remaining() == (pytest.approx(48.0 - burn), False, False)
    assert c.status == SET
    assert msg == "FULL 48.0 @START"
    # The log gets the burn up to the run's start: nothing here, since no
    # load came before.
    assert entry["start"] is True and entry["used"] == pytest.approx(0.0, abs=1e-3)
    flow_for(c, t + 0.5, 60.0, 9.5)
    assert c.used == pytest.approx(burn + 9.5 / 60.0, rel=1e-3)


# Section 10: a gap inside the run stays set after @START.
def test_a_gap_inside_the_run_stays_set_after_at_start():
    c = computer()
    t = flow_for(c, 0.0, 600.0, 10.0)
    c.check_gap(t + 3.0)
    flow_for(c, t + 5.0, 600.0, 10.0)
    ok(c, "1 FULL @START", capacity=48.0)
    assert c.status == SET | GAP
    assert c.remaining()[1] is True     # FUELREM bad


def test_a_gap_before_the_run_is_cleared_by_at_start():
    c = computer()
    t = flow_for(c, 0.0, 30.0, 0.0, tach=STOPPED)
    c.check_gap(t + 3.0)
    t = flow_for(c, t + 5.0, 30.0, 0.0, tach=STOPPED)
    # A run that has ended takes its gap with it.
    t = flow_for(c, t + 0.5, 60.0, 10.0)
    t = flow_for(c, t + 0.5, 11.0, 0.0, tach=STOPPED)
    assert c.running is False and c.status & GAP and not c.run_gap
    flow_for(c, t + 0.5, 60.0, 10.0)
    ok(c, "1 FULL @START", capacity=48.0)
    assert c.status == SET


def test_at_start_is_refused_when_the_burn_exceeds_the_load():
    c = computer()
    flow_for(c, 0.0, 3600.0, 10.0)
    assert refused(c, "1 SET 9 @START", capacity=48.0) == "BURN > LOAD"
    assert c.load is None


# Section 10: @START is refused with TACHe unwritten or not fresh.
def test_at_start_is_refused_without_a_fresh_decided_tach():
    c = computer()
    assert refused(c, "1 FULL @START", capacity=48.0, tachs=[(False, False)]) == "NO TACH"
    assert refused(c, "2 FULL @START", capacity=48.0, tachs=[(True, False)]) == "TACH INVALID"
    assert refused(c, "3 FULL @START", capacity=48.0, tachs=[(True, True)]) == "RUN UNKNOWN"
    twin = [(True, True), (False, False)]
    assert refused(c, "4 FULL @START", capacity=48.0, tachs=twin) == "TACH INVALID"


# Section 10: on a fresh boot with every engine stopped, @START equals a
# plain load.
def test_on_a_fresh_boot_with_engines_stopped_at_start_equals_a_plain_load():
    a, b = computer(), computer()
    for c in (a, b):
        c.tach(0.0, STOPPED)
    ok(a, "1 FULL @START", capacity=48.0)
    ok(b, "1 FULL", capacity=48.0)
    assert (a.load, a.used, a.status) == (b.load, b.used, b.status)


def test_at_start_after_an_earlier_load_in_the_run_marks_the_log_unusable():
    c = computer()
    t = flow_for(c, 0.0, 600.0, 10.0)
    ok(c, "1 FULL", capacity=48.0)                   # pressed mid-run
    flow_for(c, t + 0.5, 600.0, 10.0)
    _, entry = ok(c, "2 FULL @START", capacity=48.0)
    assert entry["used"] < 0 and entry["usable"] is False


# ---- outputs -------------------------------------------------------------
def test_before_a_load_remaining_endurance_and_diff_fail():
    out = computer().outputs((10.0, False, False, False), (20.0, False, False, False, True))
    assert out["FUELREM"][3] and out["ENDUR"][3] and out["FUELDIFF"][3]
    assert out["FUELUSED"] == (0.0, False, False, False)


def test_endurance_and_diff():
    c = computer()
    ok(c, "1 SET 40", capacity=48.0)
    out = c.outputs((10.0, False, False, False), (42.5, False, False, False, True))
    assert out["ENDUR"] == (14400, False, False, False)
    assert out["FUELDIFF"] == (pytest.approx(-2.5), False, False, False)
    out = c.outputs((0.0, False, False, False), (42.5, False, False, False, False))
    assert out["ENDUR"][2] is True                  # bad while the flow is 0
    assert out["FUELDIFF"][3] is True               # FUELQT never written


# ---- restore (section 2) -------------------------------------------------
def test_a_restored_engine_running_at_boot_sets_gap_and_carries_r():
    c = computer()
    c.restore({"used": 5.0, "load": 48.0, "status": SET, "run_burn": 7.0,
               "run_gap": False, "running": True})
    c.flow(0.0, 9.0, True)
    assert c.status == SET | RESTORED | GAP
    c.tach(0.0, RUN)
    assert c.running is True and c.run_burn == 7.0 and c.run_gap


def test_a_restore_with_every_engine_stopped_resets_r():
    c = computer()
    c.restore({"used": 5.0, "load": 48.0, "status": SET, "run_burn": 7.0,
               "run_gap": True, "running": True})
    assert c.to_dict(0)["run_burn"] == 7.0          # undecided: the file still stands
    c.flow(0.0, 0.0, True)
    c.tach(0.0, STOPPED)
    assert c.status == SET | RESTORED               # no flow at boot: no GAP
    assert c.running is False and c.run_burn == 0.0 and not c.run_gap


def test_a_fresh_boot_mid_run_sets_the_run_gap():
    c = computer()
    c.tach(0.0, RUN)
    assert c.run_gap is True


def test_to_dict_round_trips():
    c = computer()
    t = flow_for(c, 0.0, 600.0, 10.0)
    ok(c, "1 FULL", capacity=48.0)
    flow_for(c, t + 0.5, 600.0, 10.0)
    d = c.to_dict(1234.5)
    assert set(d) == {"used", "load", "status", "run_burn", "run_gap", "running",
                      "wall_time", "last_flow"}
    r = computer()
    r.restore(d)
    assert (r.used, r.load, r.status) == (c.used, 48.0, SET | RESTORED)
