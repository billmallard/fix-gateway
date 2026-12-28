"""The inner-loop interface (FGC1, AER-8479; doc/flight_guidance.md
section 3): its keys and grammar, the echo check, the filtered datum offset,
the one-source claims, and the stand-in inner loop flying it.
"""

import logging
from pathlib import Path

import pytest
import yaml

import fixgw.plugin as plugin_base
from fixgw import command_line, inner_loop
from fixgw.inner_loop import DatumOffset, Target, echoes, parse_request, parse_target
from fixgw.plugins.guidance.computer import Guidance
from fixgw.plugins.xplane import autopilot as xp_ap
from tests.standin_inner_loop import StandIn

YAML = Path("src/fixgw/config/database/inner_loop.yaml")


class Recorder(plugin_base.PluginBase):
    """The plugin's database API on the real database, recording writes."""

    def __init__(self, name):
        super().__init__(name, {}, {})
        self.writes = []
        self.log = logging.getLogger("test.%s" % name)

    def db_write(self, key, value):
        self.writes.append(key)
        super().db_write(key, value)


def errors(caplog):
    """The ERROR lines only: under the full suite caplog also holds DEBUG
    records an earlier test left the loggers set for."""
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]


def send(database, what):
    """What the guidance computer does: one ILCMD line, seq one past the bus's."""
    line = database.read("ILCMD")[0].split()
    seq = int(line[0]) if line and line[0].isdigit() else 0
    database.write("ILCMD", inner_loop.request_line(seq + 1, what))


def tgt(text):
    return parse_target(text)


# --------------------------------------------------------------------------
# The keys
# --------------------------------------------------------------------------
def test_inner_loop_yaml_defines_exactly_the_interface():
    items = {i["key"]: i for i in yaml.safe_load(YAML.read_text())["items"]}
    assert tuple(items) == (inner_loop.CMD_KEY,) + inner_loop.ATT_KEYS + inner_loop.STATE_KEYS
    assert items["ILCMD"]["tol"] == 0
    # ATTKEYS1 (D10): a float per axis, with an age of its own.
    for key, most in (("ILPCMD", inner_loop.PITCH_MAX), ("ILRCMD", inner_loop.BANK_MAX)):
        assert items[key]["type"] == "float", key
        assert items[key]["tol"] == inner_loop.ATT_OLD_S * 1000, key
        assert (items[key]["min"], items[key]["max"]) == (-most, most), key
    for key in ("ILENG", "ILLAT", "ILVERT", "ILROLL", "ILPITCH"):
        assert items[key]["tol"] == 1000, key
    for key in ("ILCAPS", "ILMSG"):
        assert items[key]["tol"] == 2000, key


def test_the_shipped_database_has_the_inner_loop_keys(database):
    for key in (inner_loop.CMD_KEY,) + inner_loop.ATT_KEYS + inner_loop.STATE_KEYS:
        database.get_raw_item(key)


# --------------------------------------------------------------------------
# The grammar
# --------------------------------------------------------------------------
@pytest.mark.parametrize("line, seq, verb, text", [
    ("1 ENG", 1, "ENG", None),
    ("2 diseng", 2, "DISENG", None),
    ("3 HDG 241 25", 3, "HDG", "HDG 241.0 25"),
    ("4 TRK 359.97 15", 4, "TRK", "TRK 0.0 15"),
    ("5 TRK -10 15", 5, "TRK", "TRK 350.0 15"),
    ("6 ALT 8500.4", 6, "ALT", "ALT 8500"),
    ("7 VS -700 6000", 7, "VS", "VS -700 6000"),
    ("8 IAS 110", 8, "IAS", "IAS 110"),
])
def test_a_request_parses_and_prints_in_ilcmd_form(line, seq, verb, text):
    s, v, t = parse_request(line)
    assert (s, v) == (seq, verb)
    assert (None if t is None else str(t)) == text
    if t is not None:
        assert parse_target(str(t)) == t


@pytest.mark.parametrize("line", [
    "ENG", "1", "x HDG 90 25", "1 ROL 10", "1 ENG now", "1 HDG 90",
    "1 HDG 90 0", "1 HDG 90 61", "1 HDG nan 25", "1 ALT 70000",
    "1 VS 40000 5000", "1 VS -500", "1 IAS -5",
    "1 ATT -2.50 12.00",                # retired by ATTKEYS1: ILPCMD and ILRCMD
])
def test_a_bad_request_is_refused(line):
    with pytest.raises(command_line.Refused):
        parse_request(line)


def test_a_zero_bank_is_refused_never_passed_on():
    """AFC8 item 1: a bank limit of 0 is a turn ArduPlane flies at 0.3 deg."""
    with pytest.raises(command_line.Refused) as exc:
        parse_request("1 HDG 90 0")
    assert "bank 0" in exc.value.text


def test_an_empty_target_is_none():
    assert parse_target("") is None
    assert parse_target(None) is None


@pytest.mark.parametrize("sent, held, ok", [
    ("HDG 241.0 25", "HDG 241.9 25", True),
    ("HDG 241.0 25", "HDG 242.1 25", False),
    ("HDG 359.5 25", "HDG 0.4 25", True),        # across north
    ("HDG 241.0 25", "TRK 241.0 25", False),
    ("HDG 241.0 25", "HDG 241.0 15", False),     # the bank limit must match
    ("ALT 8500", "ALT 8520", True),
    ("ALT 8500", "ALT 8521", False),
    ("VS -700 6000", "VS -700 6015", True),
    ("VS -700 6000", "VS -600 6000", False),
    ("ALT 8500", "VS 0 8500", False),
])
def test_the_echo_is_within_1_deg_and_20_ft(sent, held, ok):
    assert echoes(tgt(sent), tgt(held)) is ok


def test_no_target_echoes_only_no_target():
    assert echoes(None, None)
    assert not echoes(tgt("ALT 8500"), None)


# --------------------------------------------------------------------------
# The datum offset (section 3.1)
# --------------------------------------------------------------------------
def acquired(indicated=8500.0, own=8350.0, baro=29.92):
    """A DatumOffset past its first offset: readings at t = -2, -1 and 0."""
    d = DatumOffset()
    for t in (-2.0, -1.0, 0.0):
        d.update(indicated, own, baro, t)
    return d


def test_the_first_offset_needs_readings_that_agree_over_2_s():
    d = DatumOffset()
    d.update(8500.0, 8350.0, 29.92, 0.0)
    assert d.offset is None and d.own(8500) is None
    d.update(8501.0, 8350.0, 29.92, 1.0)
    assert d.offset is None
    d.update(8500.0, 8351.0, 29.92, 2.0)
    assert d.offset == pytest.approx(150.0)


def test_a_backlog_read_in_one_burst_sets_no_offset():
    """SITLAP1: the link's buffered messages arrive within milliseconds,
    each a stale altitude (ArduPlane at 300 ft while the EFIS reads 1227)."""
    d = DatumOffset()
    for i in range(50):
        d.update(1227.0, 300.0 + i, 29.92, i * 0.001)
    assert d.offset is None
    # Then the live link: ArduPlane's altitude agrees with the EFIS.
    for t in range(1, 5):
        d.update(1227.0, 1226.0, 29.92, float(t))
    assert d.offset == pytest.approx(1.0)


def test_the_offset_converts_both_ways():
    d = acquired()
    assert d.offset == 150.0
    assert d.own(9000) == 8850.0
    assert d.indicated(8850.0) == 9000.0
    assert not d.miscompare


def test_the_offset_steps_on_a_baro_change():
    d = acquired()
    # The pilot sets 30.12: indicated reads 200 ft higher at once.
    d.update(8700.0, 8350.0, 30.12, 1.0)
    assert d.offset == 200.0 + 150.0
    # ALT's writer applied it a cycle late: still within the settle time.
    d.update(8710.0, 8350.0, 30.12, 2.5)
    assert d.offset == 360.0
    assert not d.miscompare


def test_the_offset_otherwise_drifts_only_slowly():
    """Not a per-send difference: a 50 ft jump in the reading moves the
    offset by DRIFT_FT_S a second, not 50 ft."""
    d = acquired()
    d.update(8550.0, 8350.0, 29.92, 1.0)
    assert d.offset == pytest.approx(150.0 + inner_loop.DRIFT_FT_S)
    for t in range(2, 200):
        d.update(8550.0, 8350.0, 29.92, float(t))
    assert d.offset == pytest.approx(200.0)
    assert not d.miscompare


def test_a_frozen_alt_cannot_carry_the_target_with_the_airplane():
    """F10: ALT frozen at 8500 but still valid while the airplane sinks. A
    per-send offset would move the target down with it; the filtered one
    holds within DRIFT_FT_S a second, and the miscompare trips."""
    d = acquired()
    target_own = d.own(8500.0)
    own = 8350.0
    tripped = None
    for t in range(1, 61):
        own -= 500.0 / 60.0            # 500 fpm down, unseen on ALT
        d.update(8500.0, own, 29.92, float(t))
        if tripped is None and d.miscompare:
            tripped = t
    assert d.own(8500.0) - target_own < inner_loop.DRIFT_FT_S * 60 + 1e-6
    assert tripped is not None and tripped <= 15


# --------------------------------------------------------------------------
# One source of each key group per process (section 8)
# --------------------------------------------------------------------------
def test_a_second_autopilot_source_stays_off_and_says_who_holds_it(database, caplog):
    first = xp_ap.Autopilot(Recorder("xplane"), lambda p: None)
    assert first.enabled
    with caplog.at_level(logging.ERROR):
        second = Guidance(Recorder("guidance"), {})
    assert second.enabled is False
    assert errors(caplog) == [
        "guidance: autopilot source off: xplane already writes the autopilot keys"]
    # And it stays silent: no request channel, nothing written.
    second.tick()
    assert second.parent.writes == []


def test_the_claim_is_given_back_on_close(database):
    first = Guidance(Recorder("guidance"), {})
    first.close()
    assert xp_ap.Autopilot(Recorder("xplane"), lambda p: None).enabled


def test_a_source_with_missing_keys_takes_no_claim(database):
    class NoKeys(Recorder):
        def db_get_item(self, key):
            if key == "APENG":
                raise KeyError(key)
            return super().db_get_item(key)

    assert Guidance(NoKeys("guidance"), {}).enabled is False
    assert xp_ap.Autopilot(Recorder("xplane"), lambda p: None).enabled


def test_a_second_inner_loop_stays_off(database, caplog):
    first = StandIn(Recorder("standin"))
    assert first.enabled
    with caplog.at_level(logging.ERROR):
        second = StandIn(Recorder("other"))
    assert second.enabled is False
    assert errors(caplog) == [
        "standin: inner loop off: standin already writes the inner-loop keys"]
    first.close()
    assert StandIn(Recorder("third")).enabled


def test_the_autopilot_and_inner_loop_claims_are_separate(database):
    assert StandIn(Recorder("standin")).enabled
    assert Guidance(Recorder("guidance"), {}).enabled


# --------------------------------------------------------------------------
# The stand-in, flying ILCMD
# --------------------------------------------------------------------------
def standin(database, **kw):
    parent = Recorder("standin")
    loop = StandIn(parent, **kw)
    return loop, parent


def fly(loop, seconds, dt=0.1, database=None):
    """Fly ``seconds``. With ``database``, the held targets are sent again
    every 0.5 s, as the guidance computer does while engaged: an inner loop
    that hears no ILCMD for COMMAND_LOSS_S disengages itself."""
    n = 0
    for _ in range(int(round(seconds / dt))):
        if database is not None and n % 5 == 0:
            for t in (loop.lat, loop.vert):
                if t is not None:
                    send(database, t)
        n += 1
        loop.step(dt)


def test_an_engaged_standin_that_hears_no_ilcmd_disengages(database):
    loop, _parent = standin(database, alt_ft=5000.0)
    send(database, "ENG")
    send(database, Target("ALT", (5300,)))
    fly(loop, inner_loop.COMMAND_LOSS_S - 0.3)
    assert loop.engaged
    fly(loop, 0.5)
    assert not loop.engaged
    assert database.read("ILMSG")[0] == "Commands stopped"
    assert database.read("ILENG")[0] is False


def test_the_standin_writes_every_state_key(database):
    loop, parent = standin(database)
    loop.step(0.1)
    assert parent.writes == list(inner_loop.STATE_KEYS)
    assert database.read("ILCAPS")[0] == "HDG,TRK,ALT,VS"
    assert database.read("ILENG")[0] is False


def test_what_is_on_ilcmd_at_start_is_not_acted_on(database):
    database.write("ILCMD", "41 ENG")
    loop, _parent = standin(database)
    loop.step(0.1)
    assert database.read("ILENG")[0] is False
    send(database, "ENG")
    loop.step(0.1)
    assert database.read("ILENG")[0] is True


def test_engaged_with_no_target_it_holds_what_it_had(database):
    loop, _parent = standin(database, heading=90.0, alt_ft=5000.0)
    send(database, "ENG")
    fly(loop, 30)
    assert loop.heading == pytest.approx(90.0)
    assert loop.alt_ft == pytest.approx(5000.0)
    assert database.read("ILLAT")[0] == ""
    assert database.read("ILVERT")[0] == ""


def test_a_heading_turn_the_short_way_at_the_bank_limit(database):
    loop, _parent = standin(database, heading=350.0, alt_ft=5000.0)
    send(database, "ENG")
    send(database, Target("HDG", (30.0, 20.0)))
    loop.step(0.1)
    assert database.read("ILLAT")[0] == "HDG 30.0 20"
    banks = []
    for _ in range(120):
        fly(loop, 0.5, database=database)
        banks.append(loop.bank)
    assert max(banks) == pytest.approx(20.0)        # right, the short way
    assert min(banks) > -0.01
    assert database.read("ILROLL")[0] <= 20.0
    assert abs((loop.heading - 30.0 + 180) % 360 - 180) < 1.0


def test_vs_flies_the_rate_and_never_passes_the_altitude(database):
    loop, _parent = standin(database, heading=0.0, alt_ft=5000.0)
    send(database, "ENG")
    send(database, Target("VS", (-700, 4000)))
    peak_low, rates = 1e9, []
    for _ in range(1500):
        fly(loop, 0.1, database=database)
        peak_low = min(peak_low, loop.alt_ft)
        rates.append(loop.vs_fpm)
    assert min(rates) == pytest.approx(-700.0)
    assert peak_low >= 4000.0 - 1.0
    assert loop.alt_ft == pytest.approx(4000.0, abs=1.0)
    assert database.read("ILVERT")[0] == "VS -700 4000"
    assert database.read("ILPITCH")[0] == pytest.approx(0.0, abs=0.1)


def test_alt_holds_a_fixed_target(database):
    loop, _parent = standin(database, alt_ft=5000.0)
    send(database, "ENG")
    send(database, Target("ALT", (5300,)))
    fly(loop, 120, database=database)
    assert loop.alt_ft == pytest.approx(5300.0, abs=1.0)
    assert echoes(Target("ALT", (5300,)), tgt(database.read("ILVERT")[0]))


def test_a_target_it_cannot_fly_is_refused_on_ilmsg(database):
    loop, _parent = standin(database)
    send(database, "ENG")
    send(database, Target("IAS", (110.0,)))
    loop.step(0.1)
    assert database.read("ILMSG")[0] == "IAS is not available on this inner loop"
    assert database.read("ILVERT")[0] == ""


def test_a_bad_line_is_said_on_ilmsg(database):
    loop, _parent = standin(database)
    database.write("ILCMD", "7 HDG 90 0")
    loop.step(0.1)
    assert database.read("ILMSG")[0].startswith('ILCMD "7 HDG 90 0": bank 0')


def test_a_mode_it_did_not_set_disengages_it_with_the_reason(database):
    loop, _parent = standin(database)
    send(database, "ENG")
    send(database, Target("HDG", (90.0, 25.0)))
    loop.step(0.1)
    loop.takeover("Pilot mode")
    loop.step(0.1)
    assert database.read("ILENG")[0] is False
    assert database.read("ILLAT")[0] == ""
    assert database.read("ILMSG")[0] == "Pilot mode"
    send(database, "ENG")
    loop.step(0.1)
    assert database.read("ILENG")[0] is True
    assert database.read("ILMSG")[0] == ""


def test_disengage_drops_the_targets(database):
    loop, _parent = standin(database)
    send(database, "ENG")
    send(database, Target("ALT", (3000,)))
    loop.step(0.1)
    send(database, "DISENG")
    loop.step(0.1)
    assert database.read("ILENG")[0] is False
    assert database.read("ILVERT")[0] == ""
    assert loop.vert is None


def test_the_standin_can_offer_ias(database):
    loop, _parent = standin(database, caps=("HDG", "TRK", "ALT", "VS", "IAS"))
    loop.step(0.1)
    assert database.read("ILCAPS")[0] == "HDG,TRK,ALT,VS,IAS"


def test_a_vs_target_past_the_limits_is_refused_on_ilmsg(database):
    """VSLIM1: the grammar takes 30,000 fpm either way; an inner loop takes
    no rate past ``VS_LIMITS``, so a wrong target is never flown, at either
    level."""
    loop, _parent = standin(database, alt_ft=5000.0)
    send(database, "ENG")
    send(database, Target("VS", (-2501, 1000)))
    loop.step(0.1)
    assert database.read("ILMSG")[0] == 'ILCMD "2 VS -2501 1000": rate -2501 past -2500 to 4000'
    assert database.read("ILVERT")[0] == ""
    send(database, Target("VS", (4001, 9000)))
    loop.step(0.1)
    assert database.read("ILMSG")[0].endswith("rate 4001 past -2500 to 4000")
    for ok in (Target("VS", (-2500, 1000)), Target("VS", (4000, 9000))):
        send(database, ok)
        loop.step(0.1)
        assert database.read("ILVERT")[0] == str(ok)
