# FUELC7 (AER-8132, fix-gateway#482): the calibration report reads the fuel
# plugin's fuel_log.jsonl and prints the ratio of the fuel burned (pumped
# plus partial fills) to FUELUSED.  The fixture log covers each pairing rule:
# fills to the same level, a partial fill between them, a TANKS load that
# breaks the chain, an unusable @START entry, a TABS pair and a torn line.
import datetime
import json
from pathlib import Path

import pytest

from fixgw.plugins.fuel.computer import Computer
from fixgw.tools import fuel_report

FIXTURE = Path(__file__).parent / "fixtures" / "fuel_log.jsonl"


def fixture():
    with open(FIXTURE) as f:
        entries, bad = fuel_report.read_log(f)
    return entries, bad, fuel_report.intervals(entries)


def test_the_fixture_pairs_fills_to_the_same_level():
    entries, bad, found = fixture()
    assert len(entries) == 9
    assert bad == [(8, "not a log entry (JSONDecodeError)")]
    # FULL->FULL, FULL->ADD->FULL, FULL->FULL @START (unusable), TABS->TABS.
    # FULL->TANKS and TANKS->FULL are not the same level.
    assert [(i.number, i.level, i.used) for i in found] == [
        (1, "FULL 48.0", 9.612), (2, "FULL 48.0", 20.4),
        (3, "FULL 48.0", -1.2), (4, "TABS 30.0", 11.0)]
    assert found[1].added == pytest.approx(10.0)
    assert found[1].expect_pump == pytest.approx(10.4)
    assert found[2].skip and not found[0].skip and not found[3].skip


def test_the_ratio_is_fuel_burned_over_fuelused():
    _, _, found = fixture()
    fuel_report.apply_pumped(found, {1: 9.9, 2: 10.8, 4: 11.3})
    assert found[0].ratio == pytest.approx(9.9 / 9.612)
    # The ADD's 10 gal were burned too; the closing fill replaced the rest.
    assert found[1].ratio == pytest.approx((10.8 + 10.0) / 20.4)
    ratio, have = fuel_report.combined_ratio(found)
    assert [i.number for i in have] == [1, 2, 4]
    assert ratio == pytest.approx((9.9 + 20.8 + 11.3) / (9.612 + 20.4 + 11.0))


def test_since_and_last_choose_what_the_ratio_covers():
    _, _, found = fixture()
    fuel_report.apply_pumped(found, {1: 9.9, 2: 10.8, 4: 11.3})
    since = datetime.datetime(2026, 12, 3, tzinfo=datetime.timezone.utc)
    assert [i.number for i in fuel_report.select(found, since=since)] == [2, 3, 4]
    assert [i.number for i in fuel_report.select(found, last=2)] == [3, 4]
    ratio, have = fuel_report.combined_ratio(fuel_report.select(found, last=2))
    assert [i.number for i in have] == [4]
    assert ratio == pytest.approx(11.3 / 11.0)


def test_pumped_on_an_unusable_or_missing_interval_is_an_error():
    _, _, found = fixture()
    with pytest.raises(fuel_report.ReportError, match="not usable"):
        fuel_report.apply_pumped(found, {3: 9.0})
    with pytest.raises(fuel_report.ReportError, match="no interval 9"):
        fuel_report.apply_pumped(found, {9: 9.0})


def test_main_prints_the_ratio_and_the_corrected_k_factor(capsys):
    rc = fuel_report.main([str(FIXTURE), "--pumped", "1=9.9", "--pumped", "2=10.8",
                           "--pumped", "4=11.3", "--k-factor", "68000"])
    out = capsys.readouterr().out
    assert rc == 0
    ratio = (9.9 + 20.8 + 11.3) / (9.612 + 20.4 + 11.0)
    assert "over 3 intervals (1, 2, 4): %.4f" % ratio in out
    assert "FUELREM reads high" in out
    assert "68000 -> %.0f" % (68000 / ratio) in out
    assert "not usable: @START load fell inside an earlier run" in out
    assert "line 8 skipped" in out


def test_main_without_pumped_prints_what_to_expect_at_the_pump(capsys):
    assert fuel_report.main([str(FIXTURE)]) == 0
    out = capsys.readouterr().out
    assert "No ratio yet" in out
    assert "10.400" in out          # interval 2's expected pump


def test_main_refuses_a_bad_pumped_figure(capsys):
    assert fuel_report.main([str(FIXTURE), "--pumped", "3=9.0"]) == 2
    with pytest.raises(SystemExit):
        fuel_report.main([str(FIXTURE), "--pumped", "nine"])


def test_an_empty_log_says_how_to_start(tmp_path, capsys):
    log = tmp_path / "fuel_log.jsonl"
    log.write_text("")
    assert fuel_report.main([str(log)]) == 0
    assert "No interval yet" in capsys.readouterr().out


def test_reads_what_the_fuel_computer_logs():
    """The report's reading of the log matches the plugin's own entries, so
    a change to the entry format fails here."""
    c = Computer(start_rpm=500, tol_s=2.0, stop_s=10.0)
    lines = []

    def load(line, t):
        ack, msg, entry = c.command(line, capacity=48.0, tachs=[(True, True)])
        assert ack > 0, msg
        # As the plugin's _log_load writes it.
        record = dict(entry, time=datetime.datetime.fromtimestamp(
            t, datetime.timezone.utc).isoformat(timespec="seconds"))
        lines.append(json.dumps(record))

    def burn(t0, seconds, gph):
        t = t0
        while t <= t0 + seconds + 1e-9:
            c.flow(t, gph, True)
            c.tach(t, [(2400.0, True)])
            t += 0.5
        return t

    load("1 FULL", 0.0)
    t = burn(1.0, 1800.0, 12.0)        # 6 gal
    load("2 ADD 5", t)
    t = burn(t + 1.0, 1800.0, 8.0)      # 4 gal more
    load("3 FULL", t)
    entries, bad = fuel_report.read_log(lines)
    found = fuel_report.intervals(entries)
    assert bad == [] and len(found) == 1
    assert found[0].used == pytest.approx(10.0, abs=0.01)
    assert found[0].added == pytest.approx(5.0)
    assert found[0].expect_pump == pytest.approx(5.0, abs=0.01)
