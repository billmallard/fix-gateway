"""The audio panel's model (AUD1, AER-7360; AUD0d, AER-8024; AUD0e,
AER-8182): every verb,
every refusal, the invariants, the mode presets and the restore.  The model is the AUD0 brief,
doc/audio_panel_keys.md; the section numbers are its.  No database here:
test_plugin.py runs the same model through the gateway."""

import copy

import pytest

from fixgw.plugins.audio.panel import (
    ALL, CREW_MODE, GROUP_A, GROUP_B, GROUP_NONE, ISO, RECEIVERS, Panel, Refused, aux_level,
)

# The receivers a mode press gives a seat with the radios on (2.4): COM1 and
# COM2, and the marker at the crew's seats as at first boot.  Radios off is
# every receiver off.
CREW_ON = {"COM1": True, "COM2": True, "NAV1": False, "NAV2": False, "ADF1": False, "MKR": True}
CABIN_ON = dict(CREW_ON, MKR=False)
OFF = {r: False for r in RECEIVERS}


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
        assert (st["MIC"], st["COM1"], st["MKR"], st["ALRT"]) == (1, True, True, True)
        assert (st["COM2"], st["NAV1"], st["NAV2"], st["ADF1"], st["ISO"]) == (False,) * 5
        assert (st["VOL"], st["ALRTV"]) == (-12, 10)
    for s in (3, 4):
        st = panel.stations[s]
        assert (st["MIC"], st["COM1"], st["MKR"], st["ALRT"]) == (0, True, False, False)
        assert (st["VOL"], st["ALRTV"]) == (-12, 10)
    assert [panel.group(s) for s in (1, 2, 3, 4)] == [GROUP_A] * 4
    assert "RX" not in panel.stations[1]        # retired by AUD0d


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

def receivers(p, s):
    return {r: p.stations[s][r] for r in RECEIVERS}


@pytest.mark.parametrize("mode,groups,heard", [
    ("ALL", [GROUP_A] * 4, [CREW_ON, CREW_ON, CABIN_ON, CABIN_ON]),
    ("CREW", [GROUP_A, GROUP_A, GROUP_B, GROUP_B], [CREW_ON, CREW_ON, OFF, OFF]),
    ("ISO", [GROUP_A, GROUP_B, GROUP_B, GROUP_B], [CREW_ON, OFF, OFF, OFF]),
])
def test_a_mode_press_sets_every_stations_group_and_receivers(panel, mode, groups, heard):
    # A different state first, so the preset has something to undo.
    for line in ("1 ISO 1 ON", "2 ISO 3 ON", "3 LISTEN 4 COM1 OFF", "4 LISTEN 2 NAV2 ON",
                 "5 LISTEN 1 ADF1 ON", "6 LISTEN 3 MKR ON", "7 LISTEN 1 MKR OFF",
                 "8 MODE " + ("ALL" if mode != "ALL" else "CREW")):
        panel.apply(line)
    panel.apply("9 ISO 2 ON")
    panel.apply("10 MODE " + mode)
    assert panel.mode == {"ALL": ALL, "CREW": CREW_MODE, "ISO": ISO}[mode]
    assert [panel.group(s) for s in (1, 2, 3, 4)] == groups
    assert [receivers(panel, s) for s in (1, 2, 3, 4)] == heard
    assert not any(panel.stations[s]["ISO"] for s in (1, 2, 3, 4))


def test_a_mode_press_changes_nothing_but_isolation_and_receivers(panel):
    for line in ("1 MIC 2 2", "2 LISTEN 1 NAV1 ON", "3 LISTEN 3 ALRT ON",
                 "4 VOL 3 -30", "5 ALRTV 1 4", "6 SQL 7"):
        panel.apply(line)
    moved = set(RECEIVERS) | {"ISO"}
    keep = {s: {k: v for k, v in st.items() if k not in moved}
            for s, st in panel.stations.items()}
    for mode in ("ISO", "CREW", "ALL"):
        panel.apply("9 MODE " + mode)
        assert {s: {k: v for k, v in st.items() if k not in moved}
                for s, st in panel.stations.items()} == keep
        assert panel.sql == 7


def test_per_station_presses_refine_the_mode_until_the_next_press(panel):
    panel.apply("1 MODE CREW")
    panel.apply("2 LISTEN 3 COM1 ON")   # one passenger hears COM1
    panel.apply("3 ISO 4 ON")           # one passenger off the intercom
    assert panel.mode == CREW_MODE      # still names the last mode pressed
    assert panel.effective(3, "COM1") is True and panel.group(4) == GROUP_NONE
    panel.apply("4 MODE CREW")          # the same mode again: back to the pattern
    assert panel.effective(3, "COM1") is False and panel.group(4) == GROUP_B


def test_a_passengers_picks_do_not_survive_all_crew_all(panel):
    # The cost Bill accepted (AUD0d): CREW turns the cabin's receivers off,
    # and ALL brings back the default set, not the seat's own picks.
    panel.apply("1 LISTEN 3 NAV1 ON")
    panel.apply("2 LISTEN 3 COM1 OFF")
    panel.apply("3 MODE CREW")
    assert receivers(panel, 3) == OFF
    panel.apply("4 MODE ALL")
    assert receivers(panel, 3) == CABIN_ON


def test_every_lamp_is_what_the_seat_hears(panel):
    # The trap AUD0d removed: no layer over the receivers, so a lit receiver
    # is heard and a dark one is not, at every seat, after any press.
    for line in ("1 MODE CREW", "2 LISTEN 3 COM2 ON", "3 MODE ISO", "4 LISTEN 2 NAV1 ON"):
        panel.apply(line)
        for s in (1, 2, 3, 4):
            for r in RECEIVERS:
                assert panel.effective(s, r) is panel.stations[s][r]


def test_iso_leaves_the_copilot_a_way_back_to_the_radios(panel):
    # D3: in ISO the copilot loses the radios; selecting a COM for the mic,
    # or a receiver's own key, brings it back.
    panel.apply("1 MODE ISO")
    assert receivers(panel, 2) == OFF
    panel.apply("2 MIC 2 2")
    assert panel.effective(2, "COM2") is True
    panel.apply("3 MODE ISO")
    panel.apply("4 LISTEN 2 COM1 ON")
    assert panel.effective(2, "COM1") is True


def test_mode_refuses_an_unknown_mode(panel):
    refused(panel, "1 MODE SPLIT", "mode")
    refused(panel, "1 MODE", "args")


# ---- MIC (2.3, I3) --------------------------------------------------------

def test_mic_select_turns_on_its_com(panel):
    panel.apply("1 MODE ISO")                    # copilot's receivers off
    assert panel.apply("18 MIC 2 2") is True
    st = panel.stations[2]
    assert (st["MIC"], st["COM2"]) == (2, True)
    # At the copilot's seat, turning that COM's listen off afterwards is
    # allowed and stays off (I1 binds the pilot only).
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


# ---- LISTEN (2.5, 2.6, I1, I2) ----------------------------------------------

def test_rx_is_retired(panel):
    # AUD0d: the RX verb is gone, so an old head's RADIOS press is an
    # unknown verb, refused, and changes nothing.
    refused(panel, "19 RX 4 OFF", "RX")
    refused(panel, "19 RX 1 ON", "RX")


@pytest.mark.parametrize("mic,kept,free", [(1, "COM1", "COM2"), (2, "COM2", "COM1")])
def test_the_pilot_cannot_turn_off_the_com_their_mic_selects(panel, mic, kept, free):
    panel.apply("1 MIC 1 %d" % mic)
    panel.apply("2 LISTEN 1 %s ON" % free)
    r = refused(panel, "3 LISTEN 1 %s OFF" % kept, "I1")
    assert "I1" in r.text
    # The other COM, and every other receiver, may still go off.
    assert panel.apply("4 LISTEN 1 %s OFF" % free) is True
    assert panel.apply("5 LISTEN 1 MKR OFF") is True
    assert panel.effective(1, kept) is True


def test_a_pilot_on_intercom_only_may_turn_both_coms_off(panel):
    panel.apply("1 MIC 1 0")
    assert panel.apply("2 LISTEN 1 COM1 OFF") is True
    assert panel.apply("3 LISTEN 1 COM2 OFF") is False      # already off
    assert panel.broken() == []


def test_the_pilots_mic_select_turns_its_com_back_on(panel):
    panel.apply("1 LISTEN 1 COM2 OFF")
    panel.apply("2 MIC 1 2")
    assert panel.effective(1, "COM2") is True and panel.broken() == []


@pytest.mark.parametrize("mode", ["ALL", "CREW", "ISO"])
@pytest.mark.parametrize("mic", [0, 1, 2])
def test_every_mode_press_keeps_i1(panel, mode, mic):
    panel.apply("1 MIC 1 %d" % mic)
    panel.apply("2 MODE " + mode)
    assert panel.broken() == []
    if mic:
        assert panel.effective(1, "COM%d" % mic) is True


def test_the_copilot_may_turn_every_receiver_off(panel):
    for n, r in enumerate(RECEIVERS):
        panel.apply("%d LISTEN 2 %s OFF" % (n + 1, r))
    assert receivers(panel, 2) == OFF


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
                                  "1 LISTEN 3 COM1", "1 LISTEN 3 COM1 MAYBE"])
def test_listen_refuses_bad_arguments(panel, line):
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
    assert receivers(panel, 3) == OFF           # its receivers unchanged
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
    ("17 LISTEN 5 COM1 ON", "station"),   # h is 4
    ("17 LISTEN 0 COM1 ON", "station"),
    ("17 LISTEN one COM1 ON", "station"),
    ("17 RX 4 OFF", "RX"),                # retired by AUD0d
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
        panel.stations[1]["COM1"] = False       # the pilot's mic is on COM1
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
    saved["stations"]["1"]["COM1"] = False      # the pilot's mic is on COM1
    saved["stations"]["2"]["ALRT"] = False
    saved["stations"]["3"]["MIC"] = 2
    saved["stations"]["4"]["VOL"] = -90
    saved["stations"]["4"]["ALRTV"] = 99
    saved["sql"] = 15
    q = Panel(4)
    notes = q.restore(saved)
    assert q.stations[1]["COM1"] is True and q.stations[2]["ALRT"] is True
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


def test_a_file_from_before_aud0d_loads_and_its_rx_is_ignored(panel):
    # AUD0d: a saved state that still holds RX loads without error.  RX on
    # changes nothing; RX off is noted, because the seat now hears its lit
    # receivers.
    saved = panel.saved()
    for s in (1, 2, 3, 4):
        saved["stations"][str(s)]["RX"] = s != 3
    saved["stations"]["3"]["NAV1"] = True
    q = Panel(4)
    notes = q.restore(saved)
    assert notes == ["station 3 radio listen off is retired: its receivers now apply"]
    assert "RX" not in q.stations[3] and q.effective(3, "NAV1") is True
    assert "RX" not in q.saved()["stations"]["3"]


# ---- the AUX input (2.8, AUD0e) --------------------------------------------

def test_aux_is_off_at_every_seat_at_first_boot(panel):
    assert [(panel.stations[s]["AUX"], panel.stations[s]["AUXV"]) for s in (1, 2, 3, 4)] == [
        (False, -12)] * 4


def test_aux_is_a_switch_per_seat(panel):
    assert panel.apply("30 AUX 3 ON") is True
    assert [panel.stations[s]["AUX"] for s in (1, 2, 3, 4)] == [False, False, True, False]
    assert panel.apply("31 AUX 3 ON") is False          # absolute: the same press agrees
    assert panel.apply("32 aux 3 off") is True and panel.stations[3]["AUX"] is False
    # The crew may turn it on and off too: no invariant holds AUX.
    assert panel.apply("33 AUX 1 ON") is True
    assert panel.apply("34 AUX 1 OFF") is True


@pytest.mark.parametrize("line,cause", [
    ("1 AUX 5 ON", "station"),
    ("1 AUX 1", "args"),
    ("1 AUX 1 LOUD", "switch"),
    ("1 AUXV 1 1", "range"),
    ("1 AUXV 1 -41", "range"),
    ("1 AUXV 1 quiet", "level"),
    ("1 AUXSTEP 1", "args"),
])
def test_aux_refuses_bad_arguments(panel, line, cause):
    refused(panel, line, cause)


def test_aux_level_absolute_and_steps_hold_at_the_ends(panel):
    assert panel.apply("35 AUXV 2 -20") is True and panel.stations[2]["AUXV"] == -20
    panel.apply("36 AUXSTEP 2 +2")
    assert panel.stations[2]["AUXV"] == -18
    panel.apply("37 AUXSTEP 2 +40")
    assert panel.stations[2]["AUXV"] == 0
    assert panel.apply("38 AUXSTEP 2 +2") is False      # held at 0
    panel.apply("39 AUXSTEP 2 -99")
    assert panel.stations[2]["AUXV"] == -40
    # Only that seat's level moved.
    assert [panel.stations[s]["AUXV"] for s in (1, 3, 4)] == [-12] * 3


def test_a_mode_press_leaves_aux_alone(panel):
    panel.apply("40 AUX 3 ON")
    panel.apply("41 AUXV 3 -6")
    for mode in ("CREW", "ISO", "ALL"):
        panel.apply("42 MODE %s" % mode)
        assert (panel.stations[3]["AUX"], panel.stations[3]["AUXV"]) == (True, -6), mode


def test_isolation_leaves_aux_alone(panel):
    panel.apply("43 AUX 3 ON")
    panel.apply("44 ISO 3 ON")
    assert panel.stations[3]["AUX"] is True


def test_a_database_range_bounds_the_aux_level():
    p = Panel(2, {"AUXV": (-30, -6)})
    refused(p, "1 AUXV 1 -3", "range")
    p.apply("1 AUXSTEP 1 +40")
    assert p.stations[1]["AUXV"] == -6


# aux_level: the duck rule the mixer applies.  listens are the receivers the
# seat hears, traffic the COMs carrying audio now.
@pytest.mark.parametrize("listens,traffic,want", [
    ((), (), -12),                                  # nothing on: AUX at its level
    (("COM1",), (), -12),                           # a quiet COM ducks nothing
    (("COM1",), ("COM1",), -24),                    # traffic on a COM the seat hears
    (("COM1", "COM2"), ("COM2",), -24),
    (("COM1", "COM2"), ("COM1", "COM2"), -24),      # two COMs duck once, not twice
    (("COM1",), ("COM2",), -12),                    # traffic on a COM the seat does not hear
    ((), ("COM1", "COM2"), -12),
    (("NAV1", "ADF1", "MKR"), ("NAV1", "ADF1", "MKR"), -12),  # only a COM ducks
    (("COM1",), ("INTERCOM",), -12),                # intercom speech does not (Bill, 2026-12-13)
])
def test_aux_ducks_only_under_traffic_on_a_com_the_seat_hears(listens, traffic, want):
    assert aux_level(True, -12, listens, traffic, 12) == want


def test_aux_off_is_not_heard_with_or_without_traffic():
    assert aux_level(False, -12, ("COM1",), (), 12) is None
    assert aux_level(False, -12, ("COM1",), ("COM1",), 12) is None


@pytest.mark.parametrize("duck", [10, 12, 15])
def test_the_duck_is_partial_never_a_mute(duck):
    # At the bottom of its range, ducked by the deepest setting, AUX is still
    # a level, not silence.
    assert aux_level(True, -40, ("COM1",), ("COM1",), duck) == -40 - duck
    assert aux_level(True, 0, ("COM1",), ("COM1",), duck) == -duck


def test_the_duck_follows_the_seats_own_listens(panel):
    """A seat's duck follows its own lamps: the pilot on COM1 ducks under COM1
    traffic, the passenger who turned COM1 off does not."""
    panel.apply("50 AUX 1 ON")
    panel.apply("51 AUX 3 ON")
    panel.apply("52 LISTEN 3 COM1 OFF")

    def at(s, traffic):
        st = panel.stations[s]
        listens = [r for r in RECEIVERS if panel.effective(s, r)]
        return aux_level(st["AUX"], st["AUXV"], listens, traffic, 12)

    assert (at(1, ("COM1",)), at(3, ("COM1",))) == (-24, -12)
    assert (at(1, ()), at(3, ())) == (-12, -12)
    assert at(2, ("COM1",)) is None                     # station 2 has AUX off


def test_aux_is_saved_and_comes_back(panel):
    panel.apply("60 AUX 2 ON")
    panel.apply("61 AUXV 2 -30")
    q = Panel(4)
    assert q.restore(panel.saved()) == []
    assert (q.stations[2]["AUX"], q.stations[2]["AUXV"]) == (True, -30)


def test_a_file_from_before_aud0e_loads_with_aux_off(panel):
    saved = panel.saved()
    for st in saved["stations"].values():
        del st["AUX"], st["AUXV"]
    saved["stations"]["3"]["NAV1"] = True
    q = Panel(4)
    notes = q.restore(saved)
    assert notes == ["station %d has no AUX setting: AUX off" % s for s in (1, 2, 3, 4)]
    assert [(q.stations[s]["AUX"], q.stations[s]["AUXV"]) for s in (1, 2, 3, 4)] == [
        (False, -12)] * 4
    assert q.stations[3]["NAV1"] is True                # the rest of the file holds


def test_a_bad_aux_in_the_file_falls_back_to_its_default(panel):
    saved = panel.saved()
    saved["stations"]["2"]["AUX"] = "yes"
    saved["stations"]["2"]["AUXV"] = 7
    q = Panel(4)
    notes = q.restore(saved)
    assert "station 2 AUX 'yes' is not true or false: default" in notes
    assert "station 2 AUX level 7 is outside -40 to 0: 0 (I5)" in notes
    assert (q.stations[2]["AUX"], q.stations[2]["AUXV"]) == (False, 0)
