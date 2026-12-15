"""The audio panel's model (AUD1, AER-7360): every verb, every refusal, the
invariants, the mode presets and the restore.  The model is the AUD0 brief,
doc/audio_panel_keys.md; the section numbers are its.  No database here:
test_plugin.py runs the same model through the gateway."""

import copy

import pytest

from fixgw.plugins.audio.panel import (
    ALL, CREW_MODE, GROUP_A, GROUP_B, GROUP_NONE, ISO, Panel, Refused,
)


@pytest.fixture
def panel():
    return Panel(4)


def frozen(p):
    return (p.mode, p.sql, copy.deepcopy(p.stations))


def refused(p, line, cause=None):
    """Apply ``line``, expect a refusal that changes nothing."""
    before = frozen(p)
    with pytest.raises(Refused) as r:
        p.apply(line)
    assert frozen(p) == before
    if cause is not None:
        assert r.value.cause[1] == cause
    return r.value


# ---- defaults (6.1) -------------------------------------------------------

def test_first_boot_is_the_brief_table(panel):
    assert panel.mode == ALL and panel.sql == 3
    for s in (1, 2):
        st = panel.stations[s]
        assert (st["MIC"], st["RX"], st["COM1"], st["MKR"], st["ALRT"]) == (1, True, True, True, True)
        assert (st["COM2"], st["NAV1"], st["NAV2"], st["ADF1"], st["ISO"]) == (False,) * 5
        assert (st["VOL"], st["ALRTV"]) == (-12, 10)
    for s in (3, 4):
        st = panel.stations[s]
        assert (st["MIC"], st["RX"], st["COM1"], st["MKR"], st["ALRT"]) == (0, True, True, False, False)
        assert (st["VOL"], st["ALRTV"]) == (-12, 10)
    assert [panel.group(s) for s in (1, 2, 3, 4)] == [GROUP_A] * 4


@pytest.mark.parametrize("h", [0, 9])
def test_a_panel_has_1_to_8_stations(h):
    with pytest.raises(ValueError):
        Panel(h)


def test_one_station_is_a_pilot_and_no_copilot():
    p = Panel(1)
    assert list(p.stations) == [1]
    assert p.apply("1 MODE CREW") is True
    refused(p, "2 MIC 2 1", "station")


# ---- MODE: a preset (2.4, D2, D3) -----------------------------------------

@pytest.mark.parametrize("mode,groups,rx", [
    ("ALL", [GROUP_A] * 4, [True] * 4),
    ("CREW", [GROUP_A, GROUP_A, GROUP_B, GROUP_B], [True, True, False, False]),
    ("ISO", [GROUP_A, GROUP_B, GROUP_B, GROUP_B], [True, False, False, False]),
])
def test_a_mode_press_sets_every_stations_group_and_radio_listen(panel, mode, groups, rx):
    # A different state first, so the preset has something to undo.
    for line in ("1 ISO 1 ON", "2 ISO 3 ON", "3 RX 4 OFF", "4 RX 2 OFF",
                 "5 MODE " + ("ALL" if mode != "ALL" else "CREW")):
        panel.apply(line)
    panel.apply("6 ISO 2 ON")
    panel.apply("7 MODE " + mode)
    assert panel.mode == {"ALL": ALL, "CREW": CREW_MODE, "ISO": ISO}[mode]
    assert [panel.group(s) for s in (1, 2, 3, 4)] == groups
    assert [panel.stations[s]["RX"] for s in (1, 2, 3, 4)] == rx
    assert not any(panel.stations[s]["ISO"] for s in (1, 2, 3, 4))


def test_a_mode_press_changes_nothing_but_isolation_and_radio_listen(panel):
    for line in ("1 MIC 2 2", "2 LISTEN 1 NAV1 ON", "3 LISTEN 3 ALRT ON",
                 "4 VOL 3 -30", "5 ALRTV 1 4", "6 SQL 7"):
        panel.apply(line)
    keep = {s: {k: v for k, v in st.items() if k not in ("RX", "ISO")}
            for s, st in panel.stations.items()}
    for mode in ("ISO", "CREW", "ALL"):
        panel.apply("9 MODE " + mode)
        assert {s: {k: v for k, v in st.items() if k not in ("RX", "ISO")}
                for s, st in panel.stations.items()} == keep
        assert panel.sql == 7


def test_per_station_presses_refine_the_mode_until_the_next_press(panel):
    panel.apply("1 MODE CREW")
    panel.apply("2 RX 3 ON")         # one passenger hears the radios
    panel.apply("3 ISO 4 ON")        # one passenger off the intercom
    assert panel.mode == CREW_MODE   # still names the last mode pressed
    assert panel.stations[3]["RX"] is True and panel.group(4) == GROUP_NONE
    panel.apply("4 MODE CREW")       # the same mode again: back to the pattern
    assert panel.stations[3]["RX"] is False and panel.group(4) == GROUP_B


def test_iso_leaves_the_copilot_a_way_back_to_the_radios(panel):
    # D3: in ISO the copilot loses the radios; selecting a COM for the mic,
    # or their RX, brings them back.
    panel.apply("1 MODE ISO")
    assert panel.stations[2]["RX"] is False
    panel.apply("2 MIC 2 2")
    assert panel.stations[2]["RX"] is True and panel.stations[2]["COM2"] is True
    panel.apply("3 MODE ISO")
    panel.apply("4 RX 2 ON")
    assert panel.stations[2]["RX"] is True


def test_mode_refuses_an_unknown_mode(panel):
    refused(panel, "1 MODE SPLIT", "mode")
    refused(panel, "1 MODE", "args")


# ---- MIC (2.3, I3) --------------------------------------------------------

def test_mic_select_turns_on_its_com_and_the_radios(panel):
    panel.apply("1 MODE ISO")                    # copilot RX off
    assert panel.apply("18 MIC 2 2") is True
    st = panel.stations[2]
    assert (st["MIC"], st["COM2"], st["RX"]) == (2, True, True)
    # Turning that COM's listen off afterwards is allowed and stays off.
    panel.apply("19 LISTEN 2 COM2 OFF")
    assert panel.stations[2]["COM2"] is False and panel.stations[2]["MIC"] == 2


def test_the_pilot_and_copilot_select_on_their_own(panel):
    panel.apply("1 MIC 1 1")
    panel.apply("2 MIC 2 2")
    assert (panel.stations[1]["MIC"], panel.stations[2]["MIC"]) == (1, 2)


def test_mic_none_is_intercom_only_and_leaves_listens(panel):
    assert panel.apply("1 MIC 1 0") is True
    assert panel.stations[1]["MIC"] == 0 and panel.stations[1]["COM1"] is True


def test_a_passenger_has_no_mic_select(panel):
    r = refused(panel, "1 MIC 3 1", "I3")
    assert "I3" in r.text
    refused(panel, "1 MIC 4 2", "I3")
    assert panel.apply("1 MIC 3 0") is False     # what it already is


@pytest.mark.parametrize("line", ["1 MIC 1 3", "1 MIC 1 -1", "1 MIC 1 COM1", "1 MIC 1"])
def test_mic_refuses_a_bad_select(panel, line):
    refused(panel, line)


# ---- RX and LISTEN (2.5, 2.6, I1, I2) --------------------------------------

def test_rx_off_and_on_at_a_passenger(panel):
    assert panel.apply("19 RX 4 OFF") is True
    assert panel.stations[4]["RX"] is False
    assert panel.apply("20 RX 4 ON") is True


def test_the_pilot_always_hears_the_radios(panel):
    r = refused(panel, "1 RX 1 OFF", "I1")
    assert "I1" in r.text
    # Any single receiver may still go off, as on any panel.
    assert panel.apply("2 LISTEN 1 COM1 OFF") is True


def test_the_copilot_may_turn_the_radios_off(panel):
    assert panel.apply("1 RX 2 OFF") is True


def test_rx_gates_the_receivers_and_remembers_them(panel):
    panel.apply("1 LISTEN 3 NAV1 ON")
    assert panel.effective(3, "NAV1") is True
    panel.apply("2 RX 3 OFF")
    assert panel.effective(3, "NAV1") is False and panel.effective(3, "COM1") is False
    assert panel.stations[3]["NAV1"] is True     # the choice is kept
    panel.apply("3 RX 3 ON")
    assert panel.effective(3, "NAV1") is True and panel.effective(3, "COM1") is True


@pytest.mark.parametrize("source", ["COM1", "COM2", "NAV1", "NAV2", "ADF1", "MKR"])
def test_listen_sets_each_receiver(panel, source):
    want = not panel.stations[3][source]
    panel.apply("20 LISTEN 3 %s %s" % (source, "ON" if want else "OFF"))
    assert panel.stations[3][source] is want


def test_the_crew_always_hear_the_alerts(panel):
    for s in (1, 2):
        r = refused(panel, "1 LISTEN %d ALRT OFF" % s, "I2")
        assert "I2" in r.text
    assert panel.apply("2 LISTEN 3 ALRT ON") is True
    assert panel.apply("3 LISTEN 3 ALRT OFF") is True


@pytest.mark.parametrize("line", ["1 LISTEN 3 COM3 ON", "1 LISTEN 3 COM1 TOGGLE",
                                  "1 LISTEN 3 COM1", "1 RX 3 MAYBE"])
def test_listen_and_rx_refuse_bad_arguments(panel, line):
    refused(panel, line)


def test_switch_verbs_are_absolute_so_the_same_press_twice_agrees(panel):
    assert panel.apply("1 LISTEN 3 NAV2 ON") is True
    assert panel.apply("1 LISTEN 3 NAV2 ON") is False   # the second head's press
    assert panel.stations[3]["NAV2"] is True


# ---- ISO and the groups (2.4) ---------------------------------------------

def test_iso_takes_a_station_off_the_intercom_and_back(panel):
    panel.apply("1 MODE CREW")
    panel.apply("21 ISO 3 ON")
    assert panel.group(3) == GROUP_NONE
    assert panel.stations[3]["RX"] is False     # its radio listen unchanged
    panel.apply("22 ISO 3 OFF")
    assert panel.group(3) == GROUP_B


# ---- levels (5, I5) ---------------------------------------------------------

def test_volume_absolute_and_its_range(panel):
    assert panel.apply("22 VOL 1 -30") is True and panel.stations[1]["VOL"] == -30
    assert panel.apply("22 VOL 1 0") is True
    assert panel.apply("22 VOL 1 -40") is True
    r = refused(panel, "22 VOL 1 -41", "range")
    assert "I5" in r.text
    refused(panel, "22 VOL 1 1", "range")
    refused(panel, "22 VOL 1 loud", "level")


def test_volume_steps_hold_at_the_ends(panel):
    panel.apply("23 VOLSTEP 1 +2")
    assert panel.stations[1]["VOL"] == -10
    panel.apply("23 VOLSTEP 1 +50")
    assert panel.stations[1]["VOL"] == 0
    assert panel.apply("23 VOLSTEP 1 +2") is False      # held at 0
    panel.apply("23 VOLSTEP 1 -99")
    assert panel.stations[1]["VOL"] == -40


def test_alert_level_and_its_floor(panel):
    assert panel.apply("24 ALRTV 2 6") is True and panel.stations[2]["ALRTV"] == 6
    refused(panel, "24 ALRTV 2 -1", "range")          # below the floor
    refused(panel, "24 ALRTV 2 21", "range")
    panel.apply("25 ALRTSTEP 2 -10")
    assert panel.stations[2]["ALRTV"] == 0            # held at the floor
    panel.apply("25 ALRTSTEP 2 +30")
    assert panel.stations[2]["ALRTV"] == 20


def test_squelch_and_its_steps(panel):
    assert panel.apply("26 SQL 4") is True and panel.sql == 4
    refused(panel, "26 SQL 11", "range")
    refused(panel, "26 SQL -1", "range")
    panel.apply("27 SQLSTEP +1")
    assert panel.sql == 5
    panel.apply("27 SQLSTEP -20")
    assert panel.sql == 0
    refused(panel, "27 SQLSTEP", "args")


def test_a_database_range_bounds_the_requests():
    # The plugin passes the database's min and max in (a custom.ini change).
    p = Panel(2, {"VOL": (-30, -6)})
    refused(p, "1 VOL 1 -35", "range")
    p.apply("1 VOLSTEP 1 +40")
    assert p.stations[1]["VOL"] == -6


# ---- refusals (3) ---------------------------------------------------------

@pytest.mark.parametrize("line,cause", [
    ("", "short"),
    ("MODE ALL", "seq"),
    ("x MODE ALL", "seq"),
    ("17", "short"),
    ("17 TOGGLE 3 COM1", "TOGGLE"),
    ("17 RX 5 ON", "station"),         # h is 4
    ("17 RX 0 ON", "station"),
    ("17 RX one ON", "station"),
    ("17 VOL 1", "args"),
    ("17 VOL 1 -10 -12", "args"),
])
def test_a_bad_request_is_refused_and_changes_nothing(panel, line, cause):
    refused(panel, line, cause)


def test_verbs_and_arguments_are_not_case_sensitive(panel):
    assert panel.apply("17 mode crew") is True
    assert panel.apply("18 listen 3 nav1 on") is True


def test_the_net_under_the_verbs_refuses_a_broken_invariant(panel, monkeypatch):
    # A verb that forgot its own check is still refused by the invariant net.
    def sloppy(verb, args):
        panel.stations[1]["RX"] = False
    monkeypatch.setattr(panel, "_v_ISO", sloppy)
    refused(panel, "1 ISO 1 ON", "I1")


# ---- restore (6.1, I1 to I5) -----------------------------------------------

def test_no_file_is_the_first_boot(panel):
    assert panel.restore(None) == []
    assert panel.stations == Panel(4).stations and panel.seq == 0


def test_the_saved_state_comes_back(panel):
    for line in ("1 MODE CREW", "2 MIC 2 2", "3 LISTEN 3 NAV1 ON", "4 ISO 4 ON",
                 "5 VOL 3 -30", "6 ALRTV 1 3", "7 SQL 8"):
        panel.apply(line)
    panel.seq = 41
    saved = panel.saved()
    q = Panel(4)
    assert q.restore(saved) == []
    assert (q.mode, q.sql, q.seq, q.stations) == (panel.mode, panel.sql, 41, panel.stations)


def test_a_crew_volume_comes_back_at_least_minus_20(panel):
    panel.apply("1 VOL 1 -35")
    panel.apply("2 VOL 2 -21")
    panel.apply("3 VOL 3 -40")
    q = Panel(4)
    notes = q.restore(panel.saved())
    assert [q.stations[s]["VOL"] for s in (1, 2, 3)] == [-20, -20, -40]
    assert sum("I4" in n for n in notes) == 2


def test_a_tampered_file_is_restored_through_the_invariants(panel):
    saved = panel.saved()
    saved["stations"]["1"]["RX"] = False
    saved["stations"]["2"]["ALRT"] = False
    saved["stations"]["3"]["MIC"] = 2
    saved["stations"]["4"]["VOL"] = -90
    saved["stations"]["4"]["ALRTV"] = 99
    saved["sql"] = 15
    q = Panel(4)
    notes = q.restore(saved)
    assert q.stations[1]["RX"] is True and q.stations[2]["ALRT"] is True
    assert q.stations[3]["MIC"] == 0
    assert (q.stations[4]["VOL"], q.stations[4]["ALRTV"], q.sql) == (-40, 20, 10)
    assert q.broken() == []
    for inv in ("I1", "I2", "I3", "I5"):
        assert any(inv in n for n in notes), inv


def test_stations_above_h_are_dropped_and_new_ones_get_defaults(panel):
    panel.apply("1 LISTEN 3 NAV2 ON")
    six = Panel(6)
    six.apply("1 LISTEN 6 ADF1 ON")
    two = Panel(2)
    notes = two.restore(six.saved())
    assert list(two.stations) == [1, 2]
    assert sum("dropped" in n for n in notes) == 4      # stations 3 to 6
    eight = Panel(8)
    notes = eight.restore(panel.saved())
    assert eight.stations[3]["NAV2"] is True
    assert eight.stations[7] == Panel(8).stations[7]
    assert sum("no saved state" in n for n in notes) == 4   # stations 5 to 8


def test_bad_values_in_the_file_fall_back_to_defaults(panel):
    saved = panel.saved()
    saved["mode"] = 7
    saved["seq"] = "x"
    saved["stations"]["3"]["COM2"] = "yes"
    saved["stations"]["3"]["VOL"] = "-12"
    saved["stations"]["1"]["MIC"] = True
    q = Panel(4)
    notes = q.restore(saved)
    assert q.mode == ALL and q.seq == 0
    assert q.stations[3]["COM2"] is False and q.stations[3]["VOL"] == -12
    assert q.stations[1]["MIC"] == 1
    assert len(notes) == 4


def test_a_file_that_is_not_a_state_is_the_first_boot(panel):
    q = Panel(4)
    q.restore(["not", "a", "state"])
    assert q.stations == panel.stations
