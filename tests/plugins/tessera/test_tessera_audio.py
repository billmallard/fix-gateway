"""The Tessera audio page against the scripted panel (AUD2, AER-7458; AUD0e,
AER-8182, the AUX input).

The audio panel of doc/audio_panel_keys.md on the hand-held head.  Every
press writes one AUDCMD request and nothing else; every lamp lights from the
state keys the audio plugin writes.  A switch sends the state it does not
show, so two heads agree.  The page shows one station at a time and two
views, both the head's own choice.  Most tests run the real Tessera plugin
and the real audio plugin on the shipped database (h = 4), so a press goes
the whole way: panel, AUDCMD, the audio plugin's state, the lamp.
"""

import time

import pytest

import fixgw.plugins.audio as audio
import fixgw.plugins.tessera as tessera
from fixgw.plugins.tessera import protocol
from fixgw.plugins.tessera.page import (
    CAUTION_COLOR,
    GREY,
    OLD_COLOR,
    Page,
    PageError,
)

from tests.waiting import wait_until

from .test_tessera import SHIPPED_PAGE, Recorder, accepted, fast, rig, tile  # noqa: F401

AUDIO = "src/fixgw/config/tessera/audio.yaml"
AUDIO_ICON = "lc:e0f1"  # Lucide "headphones"
GREEN, WHITE = "#00FF00", "#FFFFFF"
MODE_BLUE = "#4D8DFF"  # MODE's centre, apart from the seat's ISO lamp

# The shipped page, view by view: key id -> the centre text, and the request
# a press writes at station 1 from the state the first boot gives it
# (doc/audio_panel_keys.md section 6.1: ALL, mics on COM1, COM1 and MKR on).
# None: the key writes nothing at station 1.  Pinned by hand.
COMMON = {
    1: ("SEAT 1", None),
    2: ("ALL", "MODE ISO"),  # MODE steps ISO, CREW, ALL, ISO
    3: ("ISO", "ISO 1 ON"),  # the seat's isolation, dark at first boot
    4: ("ALERTS", None),  # I2: the crew always hear the alerts
    5: ("NONE", None),
}
LISTEN = {
    6: ("LEVELS", None),
    7: (" MIC 1 ", "MIC 1 0"),
    8: (" COM 1 ", "LISTEN 1 COM1 OFF"),
    9: (" MIC 2 ", "MIC 1 2"),
    10: (" COM 2 ", "LISTEN 1 COM2 ON"),
    11: ("AUX", "AUX 1 ON"),  # off at first boot
    13: (" NAV 1 ", "LISTEN 1 NAV1 ON"),
    14: (" NAV 2 ", "LISTEN 1 NAV2 ON"),
    15: ("ADF", "LISTEN 1 ADF1 ON"),
    16: ("MKR", "LISTEN 1 MKR OFF"),
}
LEVELS = {
    6: ("LISTEN", None),
    7: ("-12 dB", None),
    8: ("-", "VOLSTEP 1 -2"),
    9: ("+", "VOLSTEP 1 +2"),
    10: ("+10 dB", None),
    11: ("-", "ALRTSTEP 1 -2"),
    12: ("+", "ALRTSTEP 1 +2"),
    13: ("3", None),
    14: ("-", "SQLSTEP -1"),
    15: ("+", "SQLSTEP +1"),
    16: ("-12 dB", None),
    17: ("-", "AUXSTEP 1 -2"),
    18: ("+", "AUXSTEP 1 +2"),  # MENU's key on the LISTEN view (Bill, 2026-12-07)
}
MENU = {"id": 18, "label": "MENU", "color": "#FFFFFF", "icon": "settings"}
SEAT, MODE, ISO, ALERTS, PATH, VIEW = 1, 2, 3, 4, 5, 6
TX_COM1, COM1, TX_COM2, COM2 = 7, 8, 9, 10
AUX = 11  # RADIOS until AUD0d (AER-8024) retired AUDhRX
VOL_DOWN = 8
AUX_LEVEL, AUX_DOWN, AUX_UP = 16, 17, 18


@pytest.fixture
def gateway(database, tmp_path):
    """The real audio plugin, mixer none (AUDPATH 0), started on the bus."""
    p = audio.Plugin(
        "audio",
        {"mixer": "none", "state_file": str(tmp_path / "audio_state.json")},
        {},
    )
    p.start()
    wait_until(lambda: database.read("AUDSEQ")[0] >= 1)
    yield p
    p.shutdown()


def drawn(panel):
    return {k["id"]: k for k in panel.layout}


def centre(panel):
    return {i: k.get("gauge", {}).get("t", k.get("icon")) for i, k in drawn(panel).items()}


def on_audio(panel):
    return centre(panel).get(SEAT, "").startswith("SEAT")


def look(panel, key_id):
    k = tile(panel, key_id)
    return k["label"], k["color"], k["gauge"]["p"]


def requests(database):
    """Every AUDCMD written from now on, as its text without the seq."""
    rec = Recorder()
    database.callback_add("test", "AUDCMD", rec, None)
    return rec


def verbs(rec):
    return [v.split(" ", 1)[1] for _k, v in rec.calls]


def press(p, panel, key_id, kind="ok"):
    before = len(panel.feedback)
    panel.press(key_id)
    wait_until(lambda: len(panel.feedback) > before)
    assert panel.feedback[-1] == (kind, key_id)


def settled(p, panel, test):
    """Wait until the panel has accepted a page on which `test` holds."""
    return wait_until(lambda: panel.layout and test(panel) and p.thread.ack_due is None)


# -- the page file -------------------------------------------------------------


def test_shipped_page_has_exactly_the_keys_we_specify(database, tmp_path):
    p = tessera.Plugin("tessera", {"port": "/dev/null", "page": AUDIO}, {})
    page = p.pages[0]
    assert page.name == "AUDIO" and page.station_count == 4  # variables.yaml h
    assert page.views == ["LISTEN", "LEVELS"]
    # No knob focus: opening the page leaves pyEfis's knob alone (TESS8 D9).
    assert page.focus is None
    # The head writes only the request channel, and the menu gear.
    assert page.written_keys() == ["AUDCMD", "SYSMENU"]
    assert page.command_keys() == ["AUDCMD"]
    assert set(page.shown_keys()) >= {"AUDPATH", "AUDMODE", "AUDSQL", "AUD4VOL", "AUD4AUXV"}
    for key in page.named_keys():
        database.get_raw_item(key)

    state = page.initial_state()
    values = first_boot()
    read = lambda key: (values[key], False, False, False, False, False)  # noqa: E731
    for view, spec in (("LISTEN", LISTEN), ("LEVELS", LEVELS)):
        state.view = view
        tiles, shown = page.render(read, state)
        expect = {**COMMON, **spec}
        menu = [18] if view == "LISTEN" else []
        assert [t["id"] for t in tiles] == sorted(expect) + menu
        assert {t["id"]: t.get("gauge", {}).get("t") for t in tiles if t["id"] not in menu} == {
            i: text for i, (text, _verb) in expect.items()
        }
        for key_id, (_text, verb) in expect.items():
            writes = page.press(key_id, read, shown, state.copy())[0]
            assert [v.split(" ", 1)[1] for _k, v in writes] == ([verb] if verb else []), key_id
        if menu:
            assert tiles[-1] == MENU
        else:
            assert MENU not in tiles and tiles[-1]["label"] == "AUX LEVEL"


def first_boot(h=4):
    """The state keys as the audio plugin writes them at first boot."""
    values = {"AUDMODE": 3, "AUDSQL": 3, "AUDPATH": 0, "AUDCMD": ""}
    for s in range(1, h + 1):
        crew = s <= 2
        values.update(
            {
                "AUD%dMIC" % s: 1 if crew else 0,
                "AUD%dCOM1" % s: True,
                "AUD%dCOM2" % s: False,
                "AUD%dNAV1" % s: False,
                "AUD%dNAV2" % s: False,
                "AUD%dADF1" % s: False,
                "AUD%dMKR" % s: crew,
                "AUD%dALRT" % s: crew,
                "AUD%dISO" % s: False,
                "AUD%dVOL" % s: -12,
                "AUD%dALRTV" % s: 10,
                "AUD%dAUX" % s: False,
                "AUD%dAUXV" % s: -12,
            }
        )
    return values


def test_every_label_fits_the_tile():
    """The firmware draws about 13 characters of a label and 7 of a centre."""
    page = Page.load(AUDIO)
    page.set_station_count(8)
    values = first_boot(8)
    read = lambda key: (values[key], False, False, False, False, False)  # noqa: E731
    for view in page.views:
        for station in range(1, 9):
            state = page.initial_state()
            state.view, state.station = view, station
            for t in page.buttons(read, state):
                assert len(t["label"]) <= 13, t
                assert len(t.get("gauge", {}).get("t", "")) <= protocol.GAUGE_TEXT_MAX
    for value in range(6):
        values["AUDPATH"] = value
        assert len(page.buttons(read)[PATH - 1]["gauge"]["t"]) <= 7


def test_the_full_page_fits_one_layout():
    page = Page.load(AUDIO)
    page.set_station_count(8)
    values = first_boot(8)
    read = lambda key: (values[key], False, False, False, False, False)  # noqa: E731
    for view in page.views:
        state = page.initial_state()
        state.view = view
        assert len(protocol.layout_payload(page.buttons(read, state))) < 2000


@pytest.mark.parametrize(
    "keys, extra",
    [
        ([{"id": 1, "text": "X", "press": {"command": "C", True: "A ON", False: "A OFF", "from": "K"}}], {}),
        ([{"id": 1, "text": "X", "label": "Y", "press": {"command": "C", "verb": "A", "from": "K"}}], {}),
        ([{"id": 1, "text": "X", "show": "K", "press": {"command": "C", "verb": "A", "from": "K"}}], {}),
        ([{"id": 1, "press": {"command": "C", "verb": "A", "from": "K"}}], {}),
        ([{"id": 1, "text": "TX COM1", "press": {"command": "C", "verb": "A", "from": "K"}}], {}),
        ([{"id": 1, "text": "X", "press": {"command": "C", "turn_on": "A ON", "from": "K"}}], {}),
        ([{"id": 1, "text": "X", "press": {"command": "C", "turn_on": "A", "turn_off": "B"}}], {}),
        ([{"id": 1, "text": "X", "press": {"command": "C", "verb": "A", "from": "K", "value": "1"}}], {}),
        ([{"id": 1, "label": "X", "press": {"command": "C", "verb": "A {s}"}}], {}),
        ([{"id": 1, "text": "{s}", "station": {1: "P", "other": "Q"}}], {}),
        ([{"id": 1, "text": "{s}", "station": {1: "P"}}], {"stations": "K{s}"}),
        ([{"id": 1, "label": "X", "show": "K", "only": {"stations": [1], "label": "N"}}], {"stations": "K{s}"}),
        ([{"id": 1, "text": "X", "only": {"stations": [], "label": "N"},
           "press": {"command": "C", "verb": "A", "from": "K"}}], {"stations": "K{s}"}),
        ([{"id": 1, "label": "X", "view": "B"}], {"views": ["A"]}),
        ([{"id": 1, "label": "X", "press": {"view": "B"}}], {"views": ["A"]}),
        ([{"id": 1, "label": "X", "view": "A"}, {"id": 1, "label": "Y"}], {"views": ["A", "B"]}),
        ([{"id": 1, "label": "X", "caution": [2]}], {}),
        ([{"id": 1, "label": "X"}], {"views": ["A", "A"]}),
        ([{"id": 1, "label": "X"}], {"stations": "K"}),
        ([{"id": 1, "label": "M", "press": {"command": "C", "from": "K", "step": {1: "A"}}}], {}),
        ([{"id": 1, "label": "M", "enum": {1: "A", 2: "B"},
           "press": {"command": "C", "from": "K", "step": {1: "B"}}}], {}),
        ([{"id": 1, "label": "M", "enum": {1: "A"},
           "press": {"command": "C", "from": "K", "value": 1, "step": {1: "B"}}}], {}),
        ([{"id": 1, "label": "M", "enum": {1: "A"},
           "press": {"command": "C", "from": "K", "step": {1: "b"}}}], {}),
        ([{"id": 1, "label": "M", "enum": {1: "A"},
           "press": {"command": "C", "step": {1: "B"}}}], {}),
        ([{"id": 1, "label": "MODES X", "enum": {1: "A"},
           "press": {"command": "C", "from": "K", "step": {1: "B"}}}], {}),
        ([{"id": 1, "label": "M", "enum": {1: "ISOLATE"},
           "press": {"command": "C", "from": "K", "step": {1: "B"}}}], {}),
        ([{"id": 1, "label": "M", "text": "X", "enum": {1: "A"},
           "press": {"command": "C", "from": "K", "step": {1: "B"}}}], {}),
    ],
    ids=[
        "bare-on-off",
        "lamp-with-label",
        "lamp-with-show",
        "lamp-without-text",
        "lamp-text-too-long",
        "switch-without-off",
        "switch-without-from",
        "value-not-a-number",
        "station-without-stations",
        "station-key-without-stations",
        "station-names-without-other",
        "only-on-a-value-key",
        "only-no-stations",
        "view-not-in-views",
        "press-view-not-in-views",
        "common-and-view-key-share-an-id",
        "caution-without-show",
        "views-repeat",
        "stations-without-s",
        "step-without-enum",
        "step-enum-names-other-values",
        "step-with-value",
        "step-verb-not-a-verb",
        "step-without-from",
        "step-label-too-long",
        "step-name-too-long",
        "step-with-text",
    ],
)
def test_page_file_errors(keys, extra):
    with pytest.raises(PageError):
        Page(dict({"keys": keys}, **extra))


def test_a_bare_on_off_switch_says_why():
    with pytest.raises(PageError, match="turn_on"):
        Page({"keys": [{"id": 1, "text": "X",
                        "press": {"command": "C", True: "A ON", False: "A OFF", "from": "K"}}]})


def test_two_views_may_use_one_id():
    page = Page(
        {
            "views": ["A", "B"],
            "keys": [{"id": 1, "label": "X", "view": "A"}, {"id": 1, "label": "Y", "view": "B"}],
        }
    )
    assert page.by_id[1].label == "X"


def test_the_station_count_is_the_databases(database, tmp_path):
    path = tmp_path / "page.yaml"
    path.write_text("stations: COMCMD{s}\nkeys:\n  - {id: 1, text: 'S {s}', station: {other: R}}\n")
    p = tessera.Plugin("tessera", {"port": "/dev/null", "page": str(path)}, {})
    assert p.pages[0].station_count == 4  # COMCMD1 to COMCMD4


def test_a_page_whose_station_key_is_missing_is_refused(database, tmp_path):
    import fixgw.plugin as plugin_base

    path = tmp_path / "page.yaml"
    path.write_text("stations: NOPE{s}\nkeys:\n  - {id: 1, text: 'S {s}', station: {other: R}}\n")
    with pytest.raises(plugin_base.PluginFail):
        tessera.Plugin("tessera", {"port": "/dev/null", "page": str(path)}, {})


# -- a press goes to the gateway and the lamp follows the bus -------------------


def test_the_first_boot_page(rig, database, gateway):
    p, panel = rig(page=AUDIO)
    assert settled(p, panel, lambda pn: centre(pn)[SEAT] == "SEAT 1")
    assert {i: t for i, t in centre(panel).items() if i != 18} == {
        i: text for i, (text, _v) in {**COMMON, **LISTEN}.items()
    }
    assert look(panel, MODE) == ("MODE", MODE_BLUE, 0)  # ALL, by name
    assert look(panel, TX_COM1) == ("ON", GREEN, 100)
    assert look(panel, TX_COM2) == ("OFF", WHITE, 0)
    assert look(panel, AUX) == ("OFF", WHITE, 0)  # RADIOS's key until AUD0d
    assert look(panel, ALERTS) == ("ALWAYS ON", GREEN, 100)
    assert look(panel, PATH) == ("AUDIO PATH", WHITE, 0)  # NONE: no annunciation


def test_a_dark_key_asks_on_and_lights_when_the_gateway_applies_it(rig, database, gateway):
    rec = requests(database)
    p, panel = rig(page=AUDIO)
    assert settled(p, panel, lambda pn: look(pn, 13) == ("OFF", WHITE, 0))  # NAV1
    press(p, panel, 13)
    assert verbs(rec) == ["LISTEN 1 NAV1 ON"]
    assert settled(p, panel, lambda pn: look(pn, 13) == ("ON", GREEN, 100))
    assert database.read("AUD1NAV1")[0] is True
    press(p, panel, 13)
    assert verbs(rec) == ["LISTEN 1 NAV1 ON", "LISTEN 1 NAV1 OFF"]
    assert settled(p, panel, lambda pn: look(pn, 13) == ("OFF", WHITE, 0))
    # A lamp change is an in-place update: one rebuild, the first page.
    assert panel.rebuilds == 1


def test_mode_steps_iso_crew_all_from_the_mode_it_shows(rig, database, gateway):
    """One MODE key: a press asks for the mode after the one AUDMODE shows,
    ISO, CREW, ALL and round, so ISO is one press from ALL."""
    rec = requests(database)
    p, panel = rig(page=AUDIO)
    assert settled(p, panel, lambda pn: centre(pn)[MODE] == "ALL")
    for shown, verb in (("ISO", "MODE ISO"), (" CREW ", "MODE CREW"), ("ALL", "MODE ALL")):
        press(p, panel, MODE)
        assert verbs(rec)[-1] == verb
        assert settled(p, panel, lambda pn: centre(pn)[MODE] == shown)
        assert database.read("AUDMODE")[0] == {"ISO": 1, " CREW ": 2, "ALL": 3}[shown]
    assert verbs(rec) == ["MODE ISO", "MODE CREW", "MODE ALL"]
    # A mode change is an in-place update: one rebuild, the first page.
    assert panel.rebuilds == 1


def test_a_mode_press_is_a_preset_and_the_lamps_show_it(rig, database, gateway):
    rec = requests(database)
    p, panel = rig(page=AUDIO)
    assert settled(p, panel, lambda pn: centre(pn)[MODE] == "ALL")
    press(p, panel, MODE)  # ALL to ISO
    assert verbs(rec) == ["MODE ISO"]
    assert settled(p, panel, lambda pn: centre(pn)[MODE] == "ISO")
    # ISO leaves the copilot off the radios (brief D3): station 2's receiver
    # lamps show it, since they are what the seat hears (AUD0d).
    press(p, panel, SEAT)
    assert settled(p, panel, lambda pn: centre(pn)[SEAT] == "SEAT 2")
    assert look(panel, COM1) == ("OFF", WHITE, 0) and look(panel, COM2)[0] == "OFF"
    assert tile(panel, SEAT)["label"] == "COPILOT"
    # Round to ISO again (CREW, ALL, ISO) applies its preset again.
    press(p, panel, COM1)
    assert settled(p, panel, lambda pn: look(pn, COM1)[0] == "ON")
    for shown in (" CREW ", "ALL", "ISO"):
        press(p, panel, MODE)
        assert settled(p, panel, lambda pn: centre(pn)[MODE] == shown)
    assert verbs(rec) == ["MODE ISO", "LISTEN 2 COM1 ON", "MODE CREW", "MODE ALL", "MODE ISO"]
    assert look(panel, COM1)[0] == "OFF"


def test_selecting_a_mic_follows_the_gateway(rig, database, gateway):
    rec = requests(database)
    p, panel = rig(page=AUDIO)
    assert settled(p, panel, lambda pn: look(pn, TX_COM2)[0] == "OFF")
    press(p, panel, TX_COM2)
    assert verbs(rec) == ["MIC 1 2"]
    # The gateway turns COM2's listen on with the mic (brief 2.3).
    assert settled(
        p, panel,
        lambda pn: look(pn, TX_COM2)[0] == "ON" and look(pn, TX_COM1)[0] == "OFF"
        and look(pn, 10)[0] == "ON",
    )
    press(p, panel, TX_COM2)  # lit: the mic goes to none, intercom only
    assert verbs(rec) == ["MIC 1 2", "MIC 1 0"]
    assert settled(p, panel, lambda pn: look(pn, TX_COM2)[0] == "OFF")
    assert database.read("AUD1MIC")[0] == 0


def test_fixed_keys_show_their_state_and_take_no_press(rig, database, gateway):
    rec = requests(database)
    p, panel = rig(page=AUDIO)
    assert settled(p, panel, lambda pn: look(pn, ALERTS)[0] == "ALWAYS ON")
    press(p, panel, ALERTS, "alert")
    press(p, panel, SEAT)  # the copilot: alerts fixed too
    assert settled(p, panel, lambda pn: centre(pn)[SEAT] == "SEAT 2")
    assert look(panel, ALERTS) == ("ALWAYS ON", GREEN, 100)
    press(p, panel, ALERTS, "alert")
    assert rec.calls == []


def test_the_pilots_mic_com_lamp_stays_lit_when_pressed(rig, database, gateway):
    # I1 (AUD0d): the pilot cannot turn off the listen of the COM their mic
    # selects.  The press is sent and refused, and the lamp stays lit.
    rec = requests(database)
    p, panel = rig(page=AUDIO)
    assert settled(p, panel, lambda pn: look(pn, COM1) == ("ON", GREEN, 100))
    press(p, panel, COM1)
    assert verbs(rec) == ["LISTEN 1 COM1 OFF"]
    time.sleep(0.3)
    assert database.read("AUD1COM1")[0] is True
    assert look(panel, COM1) == ("ON", GREEN, 100)


def test_a_passenger_has_no_mic_and_chooses_the_alerts(rig, database, gateway):
    rec = requests(database)
    p, panel = rig(page=AUDIO)
    assert accepted(p, panel)
    press(p, panel, SEAT)
    press(p, panel, SEAT)
    assert settled(p, panel, lambda pn: centre(pn)[SEAT] == "SEAT 3")
    assert tile(panel, SEAT)["label"] == "PASSENGER"
    assert look(panel, TX_COM1) == ("CREW ONLY", GREY, 0)
    assert look(panel, TX_COM2) == ("CREW ONLY", GREY, 0)
    assert look(panel, ALERTS) == ("OFF", WHITE, 0)
    press(p, panel, TX_COM1, "alert")
    press(p, panel, ALERTS)
    assert verbs(rec) == ["LISTEN 3 ALRT ON"]
    assert settled(p, panel, lambda pn: look(pn, ALERTS) == ("ON", GREEN, 100))
    # The seat's lit receiver is what it hears: one press turns it off there
    # and nowhere else.
    press(p, panel, COM1)
    assert verbs(rec)[-1] == "LISTEN 3 COM1 OFF"
    assert settled(p, panel, lambda pn: look(pn, COM1)[0] == "OFF")
    assert database.read("AUD3COM1")[0] is False and database.read("AUD1COM1")[0] is True


def test_the_seat_key_steps_through_the_stations_and_wraps(rig, database, gateway):
    p, panel = rig(page=AUDIO)
    assert accepted(p, panel)
    seen = []
    for _n in range(5):
        seen.append((centre(panel)[SEAT], tile(panel, SEAT)["label"]))
        before = panel.layouts_accepted
        press(p, panel, SEAT)
        wait_until(lambda: panel.layouts_accepted > before and p.thread.ack_due is None)
    assert seen == [
        ("SEAT 1", "PILOT"),
        ("SEAT 2", "COPILOT"),
        ("SEAT 3", "PASSENGER"),
        ("SEAT 4", "PASSENGER"),
        ("SEAT 1", "PILOT"),
    ]


def test_levels_step_once_per_press(rig, database, gateway):
    rec = requests(database)
    p, panel = rig(page=AUDIO)
    assert accepted(p, panel)
    press(p, panel, VIEW)
    assert settled(p, panel, lambda pn: centre(pn)[VIEW] == "LISTEN")
    assert centre(panel)[7] == "-12 dB" and centre(panel)[10] == "+10 dB"
    press(p, panel, VOL_DOWN)
    assert settled(p, panel, lambda pn: centre(pn)[7] == "-14 dB")
    press(p, panel, 12)  # ALERT LEVEL +
    press(p, panel, 15)  # SQUELCH +
    assert settled(p, panel, lambda pn: centre(pn)[10] == "+12 dB" and centre(pn)[13] == "4")
    assert verbs(rec) == ["VOLSTEP 1 -2", "ALRTSTEP 1 +2", "SQLSTEP +1"]
    # A page resend (no answer in time) resends the page, never a request.
    panel.ignore_cfg_end = 1
    database.write("AUDSQL", 5)  # any change, to push the page again
    wait_until(lambda: p.thread.counters["resends"] >= 1, timeout=5)
    assert settled(p, panel, lambda pn: centre(pn)[13] == "5")
    assert len(rec.calls) == 3


def test_a_rail_tap_opens_the_listen_view_and_keeps_the_seat(rig, database, gateway):
    p, panel = rig(pages=[(SHIPPED_PAGE, None), (AUDIO, AUDIO_ICON)])
    assert accepted(p, panel)
    wait_until(lambda: p.thread.rail_ok)
    panel.tap_rail(1)
    assert settled(p, panel, lambda pn: on_audio(pn))
    assert centre(panel)[SEAT] == "SEAT 1"
    press(p, panel, SEAT)
    press(p, panel, VIEW)
    assert settled(p, panel, lambda pn: centre(pn)[VIEW] == "LISTEN" and centre(pn)[SEAT] == "SEAT 2")
    panel.tap_rail(0)
    assert settled(p, panel, lambda pn: not on_audio(pn))
    panel.tap_rail(1)
    assert settled(p, panel, lambda pn: on_audio(pn))
    assert centre(panel)[VIEW] == "LEVELS"
    assert centre(panel)[SEAT] == "SEAT 2"
    # Opening the page writes nothing: the knob and the audio state stay.
    assert database.read("AUDCMD")[0] == ""


# -- a press acts on what the panel shows -------------------------------------


def test_a_press_sends_the_target_from_the_lamp_shown_not_the_bus():
    """Two heads, one lamp dark on both.  Both press: both ask ON, and the
    result is on, where a toggle would have left it off.  Here the second
    head's lamp still shows OFF after the first head's request landed."""
    page = Page.load(AUDIO)
    page.set_station_count(4)
    values = first_boot()
    read = lambda key: (values[key], False, False, False, False, False)  # noqa: E731
    state = page.initial_state()
    _tiles, shown = page.render(read, state)  # NAV1 dark on both heads
    values["AUD1NAV1"] = True  # head 1's request applied
    values["AUDCMD"] = "1 LISTEN 1 NAV1 ON"
    writes = page.press(13, read, shown, state)[0]  # head 2, still showing dark
    assert writes == [("AUDCMD", "2 LISTEN 1 NAV1 ON")]


def test_a_mode_press_asks_for_the_mode_after_the_one_shown_not_the_bus():
    """Two heads both show ALL and both press MODE: both ask ISO, and the
    aircraft ends in ISO, where a step from the bus would have gone on to
    CREW."""
    page = Page.load(AUDIO)
    page.set_station_count(4)
    values = first_boot()
    read = lambda key: (values[key], False, False, False, False, False)  # noqa: E731
    state = page.initial_state()
    _tiles, shown = page.render(read, state)  # ALL on both heads
    values["AUDMODE"] = 1  # head 1's MODE ISO applied
    values["AUDCMD"] = "1 MODE ISO"
    writes = page.press(MODE, read, shown, state)[0]  # head 2, still showing ALL
    assert writes == [("AUDCMD", "2 MODE ISO")]


@pytest.mark.parametrize("value", [0, 4, None])
def test_a_mode_the_page_does_not_name_reads_no_data_and_takes_no_press(value):
    page = Page.load(AUDIO)
    page.set_station_count(4)
    values = dict(first_boot(), AUDMODE=value)
    read = lambda key: (values[key], False, False, False, False, False)  # noqa: E731
    tiles, shown = page.render(read)
    assert tiles[MODE - 1]["label"] == "NO DATA" and tiles[MODE - 1]["color"] == GREY
    assert page.press(MODE, read, shown, page.initial_state())[0] == []


def test_a_press_before_the_new_seat_is_accepted_acts_on_the_seat_shown(
    rig, database, gateway
):
    rec = requests(database)
    p, panel = rig(page=AUDIO)
    assert settled(p, panel, lambda pn: centre(pn)[SEAT] == "SEAT 1")
    panel.ignore_cfg_end = 99
    press(p, panel, SEAT)
    wait_until(lambda: len(panel.lines("AD_CFG_END")) >= 2)
    assert centre(panel)[SEAT] == "SEAT 1"
    press(p, panel, 13)  # NAV1, as the panel still shows it: station 1
    assert verbs(rec) == ["LISTEN 1 NAV1 ON"]


# -- the audio path and a stopped audio plugin ----------------------------------


@pytest.mark.parametrize(
    "value, text, caution",
    [
        (0, "NONE", False),
        (1, "DIGITAL", False),
        (2, "ANALOG", True),
        (3, "SIM", False),
        (4, "UNKNOWN", True),
        (5, "PENDING", True),
    ],
)
def test_the_audio_path_shows_each_state_and_annunciates_2_4_5(value, text, caution):
    page = Page.load(AUDIO)
    page.set_station_count(4)
    values = dict(first_boot(), AUDPATH=value)
    read = lambda key: (values[key], False, False, False, False, False)  # noqa: E731
    t = page.buttons(read)[PATH - 1]
    assert t["gauge"]["t"] == text and t["label"] == "AUDIO PATH"
    assert (t["color"], t["gauge"]["p"]) == ((CAUTION_COLOR, 0) if caution else (WHITE, 0))


def test_a_stopped_audio_plugin_greys_every_lamp_and_refuses_presses(rig, database):
    """No audio plugin: AUDPATH (tol 2 s) goes old.  The state keys have no
    tol, so on their own they would still look current."""
    rec = requests(database)
    path = database.get_raw_item("AUDPATH")
    path.tol = 0  # the test sets old itself, not the clock
    path.set(0, old=False, bad=False, fail=False)
    for key, value in first_boot().items():
        if key not in ("AUDCMD", "AUDPATH"):
            database.write(key, value)
    p, panel = rig(page=AUDIO)
    assert settled(p, panel, lambda pn: centre(pn)[MODE] == "ALL")
    path.old = True
    assert settled(p, panel, lambda pn: look(pn, MODE) == ("NO DATA", GREY, 0))
    assert centre(panel)[MODE] == " MODE "
    for key_id in (ISO, ALERTS, TX_COM1, COM1, 13, 16):
        assert look(panel, key_id) == ("NO DATA", GREY, 0), key_id
    assert tile(panel, PATH)["gauge"] == {"p": 0, "t": "NO DATA"}
    assert tile(panel, PATH)["color"] == CAUTION_COLOR
    for key_id in (MODE, COM1, 13):
        press(p, panel, key_id, "alert")
    # The seat and view keys still work: they write nothing.
    press(p, panel, VIEW)
    assert settled(p, panel, lambda pn: centre(pn)[VIEW] == "LISTEN")
    assert tile(panel, 7)["color"] == OLD_COLOR  # VOLUME, shown as old
    press(p, panel, VOL_DOWN, "alert")
    assert rec.calls == []


def test_the_audio_page_writes_no_key_but_audcmd(rig, database, gateway):
    """Press every key but the gear in both views at every station: the head
    writes AUDCMD and nothing else."""
    p, panel = rig(page=AUDIO)
    written = []
    real = p.db_write

    def db_write(key, value):
        written.append(key)
        real(key, value)

    p.db_write = db_write
    assert accepted(p, panel)
    presses = 0
    for _view in range(2):
        for _seat in range(4):
            for key_id in sorted(drawn(panel)):
                if key_id in (SEAT, VIEW) or drawn(panel)[key_id].get("icon") == "settings":
                    continue
                before = len(panel.feedback)
                panel.press(key_id)
                wait_until(lambda: len(panel.feedback) > before)
                presses += 1
            seat = centre(panel)[SEAT]
            press(p, panel, SEAT)
            settled(p, panel, lambda pn: centre(pn)[SEAT] != seat)
        view = centre(panel)[VIEW]
        press(p, panel, VIEW)
        settled(p, panel, lambda pn: centre(pn)[VIEW] != view)
    assert set(written) == {"AUDCMD"}
    assert presses == 4 * (13 + 16)  # both views, every station; MENU on LISTEN only
    # One write per press at most: a refused or fixed key writes none.
    assert len(written) < presses




def test_iso_is_lit_while_the_seat_is_isolated(rig, database, gateway):
    """Bill, 2026-12-07: the seat's key reads ISO and lights while the seat is
    isolated (AUDsISO true), as the usual panels do."""
    rec = requests(database)
    p, panel = rig(page=AUDIO)
    assert settled(p, panel, lambda pn: look(pn, ISO) == ("OFF", WHITE, 0))
    press(p, panel, ISO)
    assert verbs(rec) == ["ISO 1 ON"]
    assert settled(p, panel, lambda pn: look(pn, ISO) == ("ON", GREEN, 100))
    assert database.read("AUD1ISO")[0] is True and database.read("AUD1GRP")[0] == 0
    press(p, panel, ISO)
    assert verbs(rec) == ["ISO 1 ON", "ISO 1 OFF"]
    assert settled(p, panel, lambda pn: look(pn, ISO) == ("OFF", WHITE, 0))
    # The aircraft's mode stays MODE's: its caption, its centre, no ring.
    assert look(panel, MODE) == ("MODE", MODE_BLUE, 0) and centre(panel)[MODE] == "ALL"


def test_mode_takes_no_press_at_a_passengers_seat(rig, database, gateway):
    """Bill, 2026-12-07: MODE acts on the whole aircraft, so only the crew's
    seats press it.  A passenger's view still shows the mode."""
    rec = requests(database)
    p, panel = rig(page=AUDIO)
    assert accepted(p, panel)
    press(p, panel, SEAT)
    assert settled(p, panel, lambda pn: centre(pn)[SEAT] == "SEAT 2")
    assert look(panel, MODE) == ("MODE", MODE_BLUE, 0)
    for seat in ("SEAT 3", "SEAT 4"):
        press(p, panel, SEAT)
        assert settled(p, panel, lambda pn: centre(pn)[SEAT] == seat)
        assert look(panel, MODE) == ("SET BY CREW", MODE_BLUE, 0)
        assert centre(panel)[MODE] == "ALL"
        press(p, panel, MODE, "alert")
    assert rec.calls == []
    press(p, panel, SEAT)  # round to the pilot: MODE takes a press again
    assert settled(p, panel, lambda pn: centre(pn)[SEAT] == "SEAT 1")
    press(p, panel, MODE)
    assert verbs(rec) == ["MODE ISO"]


@pytest.mark.parametrize("station", range(3, 9))
def test_mode_is_set_by_crew_at_every_passenger_seat(station):
    page = Page.load(AUDIO)
    page.set_station_count(8)
    values = first_boot(8)
    read = lambda key: (values[key], False, False, False, False, False)  # noqa: E731
    state = page.initial_state()
    state.station = station
    tiles, shown = page.render(read, state)
    assert tiles[MODE - 1]["label"] == "SET BY CREW"
    assert page.press(MODE, read, shown, state)[0] == []


def test_a_four_or_five_character_lamp_centre_is_padded_to_fit_the_lit_ring():
    """The firmware draws 4 characters at 28 px and 5 at 24, wider than a lit
    ring's inside; 6 or more draw at 20 px (ui.cpp gauge_font, the AUD2 render)."""
    page = Page({"keys": [
        {"id": 1, "text": "CREW", "press": {"command": "C", "verb": "A", "from": "K"}},
        {"id": 2, "text": "ALL", "press": {"command": "C", "verb": "A", "from": "K"}},
        {"id": 3, "text": "MIC 1", "press": {"command": "C", "verb": "A", "from": "K"}},
    ]})
    tiles = page.buttons(lambda key: (True, False, False, False, False, False))
    assert [t["gauge"]["t"] for t in tiles] == [" CREW ", "ALL", " MIC 1 "]


# -- the AUX input (AUD0e, AER-8182) -------------------------------------------


def test_aux_lights_when_the_gateway_turns_it_on_at_the_seat_shown(rig, database, gateway):
    rec = requests(database)
    p, panel = rig(page=AUDIO)
    assert settled(p, panel, lambda pn: look(pn, AUX) == ("OFF", WHITE, 0))
    press(p, panel, SEAT)
    press(p, panel, SEAT)
    assert settled(p, panel, lambda pn: centre(pn)[SEAT] == "SEAT 3")
    press(p, panel, AUX)
    assert verbs(rec) == ["AUX 3 ON"]
    assert settled(p, panel, lambda pn: look(pn, AUX) == ("ON", GREEN, 100))
    assert database.read("AUD3AUX")[0] is True and database.read("AUD1AUX")[0] is False
    press(p, panel, AUX)
    assert verbs(rec) == ["AUX 3 ON", "AUX 3 OFF"]
    assert settled(p, panel, lambda pn: look(pn, AUX) == ("OFF", WHITE, 0))


def test_the_aux_level_steps_once_per_press(rig, database, gateway):
    rec = requests(database)
    p, panel = rig(page=AUDIO)
    assert accepted(p, panel)
    press(p, panel, VIEW)
    assert settled(p, panel, lambda pn: centre(pn)[VIEW] == "LISTEN")
    assert centre(panel)[AUX_LEVEL] == "-12 dB"
    assert tile(panel, AUX_LEVEL)["label"] == "AUX LEVEL"
    press(p, panel, AUX_DOWN)
    assert settled(p, panel, lambda pn: centre(pn)[AUX_LEVEL] == "-14 dB")
    press(p, panel, AUX_UP)
    press(p, panel, AUX_UP)
    assert settled(p, panel, lambda pn: centre(pn)[AUX_LEVEL] == "-10 dB")
    assert verbs(rec) == ["AUXSTEP 1 -2", "AUXSTEP 1 +2", "AUXSTEP 1 +2"]
    assert database.read("AUD1AUXV")[0] == -10


def test_menu_is_on_the_listen_view_one_show_press_from_levels(rig, database, gateway):
    """Bill's exception, 2026-12-07: key 18 on the LEVELS view is AUX LEVEL +,
    not MENU.  The LISTEN view keeps MENU, one SHOW press away."""
    menu = Recorder()
    database.callback_add("test", "SYSMENU", menu, None)
    rec = requests(database)
    p, panel = rig(page=AUDIO)
    assert settled(p, panel, lambda pn: centre(pn)[VIEW] == "LEVELS")  # LISTEN shown
    assert tile(panel, 18) == MENU
    press(p, panel, VIEW)
    assert settled(p, panel, lambda pn: centre(pn)[VIEW] == "LISTEN")  # LEVELS shown
    assert centre(panel)[18] == "+" and tile(panel, 18)["label"] == "AUX LEVEL"
    press(p, panel, 18)
    assert verbs(rec) == ["AUXSTEP 1 +2"] and menu.calls == []
    press(p, panel, VIEW)
    assert settled(p, panel, lambda pn: centre(pn)[VIEW] == "LEVELS")
    press(p, panel, 18)
    wait_until(lambda: menu.calls)
    assert menu.calls[0] == ("SYSMENU", True)
    assert verbs(rec) == ["AUXSTEP 1 +2"]


def test_a_mode_press_leaves_the_aux_lamp_as_it_was(rig, database, gateway):
    rec = requests(database)
    p, panel = rig(page=AUDIO)
    assert settled(p, panel, lambda pn: look(pn, AUX)[0] == "OFF")
    press(p, panel, AUX)
    assert settled(p, panel, lambda pn: look(pn, AUX)[0] == "ON")
    press(p, panel, MODE)  # ALL to ISO: the receivers move, AUX does not
    assert settled(p, panel, lambda pn: centre(pn)[MODE] == "ISO")
    assert look(panel, AUX) == ("ON", GREEN, 100)
    assert verbs(rec) == ["AUX 1 ON", "MODE ISO"]
