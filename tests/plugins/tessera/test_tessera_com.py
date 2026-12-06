"""The Tessera COM pages against the scripted panel (TESS6, AER-7228).

One page per COM radio (database/com_radio.yaml).  Every value is the
radio's report; a press only asks: FLIP-FLOP writes "<seq> SWAP" to COMCMDd, and STANDBY
pulses pyEfis's standby-focus button, which gives the knob to the standby
frequency.  The page never writes a frequency.  The plugin runs on its own
thread with the real database and real pyserial, talking to panel.py over a
pty.
"""

import time

import pytest

import yaml

import fixgw.plugin as plugin_base
import fixgw.plugins.tessera as tessera
from fixgw.plugins.tessera.page import BAD_TEXT, OLD_COLOR, Page, PageError, command_line

from tests.waiting import wait_until

from .test_tessera import Recorder, accepted, fast, rig, tile  # noqa: F401

PAGES = {1: "src/fixgw/config/tessera/com_1.yaml",
         2: "src/fixgw/config/tessera/com_2.yaml"}

# The shipped page, key by key: (key id, label, the key shown, its text for
# the value FRESH gives it).  Pinned by hand, so a reshuffle shows up here.
SHOWN = [
    (1, "ACTIVE", "COMACTFREQ{}", "121.500"),
    (2, "ACTIVE NAME", "COMACTNAME{}", "TOWER"),
    (4, "STANDBY", "COMSTDFREQ{}", "118.005"),
    (5, "STANDBY NAME", "COMSTDNAME{}", "ATIS"),
    (7, "TX", "COMACTTX{}", "TX"),
    (8, "RX", "COMACTRX{}", "--"),
    (9, "STANDBY RX", "COMSTDRX{}", "RX"),
    (10, "VOLUME", "COMRXVOL{}", "7"),
    (11, "SQUELCH", "COMSQUELCH{}", "3"),
]
FRESH = {
    "COMACTFREQ{}": 121.5,
    "COMACTNAME{}": "TOWER",
    "COMSTDFREQ{}": 118.005,
    "COMSTDNAME{}": "ATIS",
    "COMACTTX{}": True,
    "COMACTRX{}": False,
    "COMSTDRX{}": True,
    "COMRXVOL{}": 7.0,
    "COMSQUELCH{}": 3.0,
}
FLIP_FLOP = 3
STANDBY = 4


def report(database, n, **changes):
    """The radio's report: every shown key written fresh."""
    values = {k.format(n): v for k, v in FRESH.items()}
    values.update(changes)
    for key, value in values.items():
        database.get_raw_item(key).set(value, old=False, bad=False, fail=False)


@pytest.mark.parametrize("n", [1, 2])
def test_shipped_page_has_exactly_the_keys_we_specify(database, n):
    page = Page.load(PAGES[n])
    assert page.name == "COM{}".format(n)
    shown = [(k.id, k.label, k.show) for k in page.keys if k.show]
    assert shown == [(i, label, key.format(n)) for i, label, key, _t in SHOWN]
    presses = {k.id: k.press for k in page.keys if k.press}
    assert presses == {
        FLIP_FLOP: ("command", "COMCMD{}".format(n), "SWAP"),
        STANDBY: ("pulse", "TSBTN15{}".format(n), None),
        18: ("pulse", "SYSMENU", None),
    }
    # The rail gives the knob to the standby frequency, as a tap on it does.
    assert page.focus == "TSBTN15{}".format(n)
    for key in page.named_keys():
        database.get_raw_item(key)
    for key in page.pulsed_keys():
        assert database.get_raw_item(key).typestring == "bool"


@pytest.mark.parametrize("n", [1, 2])
def test_the_page_never_writes_a_frequency(n):
    """The radio's report is the only source of the values; the page writes
    the swap request, the focus button and the menu, nothing else."""
    page = Page.load(PAGES[n])
    assert page.written_keys() == sorted(
        ["COMCMD{}".format(n), "TSBTN15{}".format(n), "SYSMENU"]
    )
    assert not set(page.written_keys()) & set(page.shown_keys())


def test_every_key_shows_the_radios_report(rig, database):
    report(database, 1)
    p, panel = rig(page=PAGES[1])
    assert accepted(p, panel)
    for key_id, label, _key, text in SHOWN:
        t = tile(panel, key_id)
        assert (t["label"], t["gauge"]["t"]) == (label, text), key_id


def test_flip_flop_asks_and_the_page_follows_the_radio(rig, database):
    report(database, 1)
    rec = Recorder()
    for key in ("COMCMD1", "COMACTFREQ1", "COMSTDFREQ1"):
        database.callback_add("test", key, rec, None)
    p, panel = rig(page=PAGES[1])
    assert accepted(p, panel)
    assert panel.press(FLIP_FLOP)
    wait_until(lambda: ("ok", FLIP_FLOP) in panel.feedback)
    # The press is a command, "<seq> SWAP", and no frequency is written.
    assert rec.calls == [("COMCMD1", "1 SWAP")]
    assert tile(panel, 1)["gauge"]["t"] == "121.500"
    assert tile(panel, 4)["gauge"]["t"] == "118.005"
    # The radio swaps and reports it; the page follows.
    report(database, 1, COMACTFREQ1=118.005, COMSTDFREQ1=121.5)
    wait_until(lambda: tile(panel, 1)["gauge"]["t"] == "118.005")
    wait_until(lambda: tile(panel, 4)["gauge"]["t"] == "121.500")


def test_a_refused_swap_changes_nothing(rig, database):
    report(database, 1)
    p, panel = rig(page=PAGES[1])
    assert accepted(p, panel)
    assert panel.press(FLIP_FLOP)
    wait_until(lambda: ("ok", FLIP_FLOP) in panel.feedback)
    report(database, 1)  # the radio reports the same frequencies again
    assert tile(panel, 1)["gauge"]["t"] == "121.500"
    assert tile(panel, 4)["gauge"]["t"] == "118.005"


def test_a_tap_on_standby_gives_the_knob_to_it(rig, database):
    report(database, 2)
    rec = Recorder()
    for key in ("TSBTN152", "COMSTDFREQ2", "COMSTDFREQSET2"):
        database.callback_add("test", key, rec, None)
    p, panel = rig(page=PAGES[2])
    assert accepted(p, panel)
    assert panel.press(STANDBY)
    wait_until(lambda: ("ok", STANDBY) in panel.feedback)
    assert rec.calls == [("TSBTN152", True), ("TSBTN152", False)]


def test_the_knobs_tune_shows_when_the_radio_reports_it(rig, database):
    """pyEfis's knob writes COMSTDFREQSETd; the page shows COMSTDFREQd, so
    a tune shows only once the radio has taken it."""
    report(database, 1)
    p, panel = rig(page=PAGES[1])
    assert accepted(p, panel)
    database.write("COMSTDFREQSET1", 127850)
    time.sleep(0.3)
    assert tile(panel, 4)["gauge"]["t"] == "118.005"
    report(database, 1, COMSTDFREQ1=127.85)
    wait_until(lambda: tile(panel, 4)["gauge"]["t"] == "127.850")


def test_a_silent_radio_goes_amber_then_dashes(rig, database):
    report(database, 1)
    p, panel = rig(page=PAGES[1])
    assert accepted(p, panel)
    database.get_raw_item("COMACTFREQ1").set(121.5, old=True)
    wait_until(lambda: tile(panel, 1)["color"] == OLD_COLOR)
    assert tile(panel, 1)["gauge"]["t"] == "121.500"  # still shown, in amber
    database.get_raw_item("COMACTFREQ1").set(121.5, fail=True)
    wait_until(lambda: tile(panel, 1)["gauge"]["t"] == BAD_TEXT)



# -- the FLIP-FLOP command (Bill's ruling on AER-7243: COMCMDd, as FPLCMD) ----


def test_each_press_takes_the_next_seq_from_the_bus(rig, database):
    report(database, 1)
    rec = Recorder()
    database.callback_add("test", "COMCMD1", rec, None)
    p, panel = rig(page=PAGES[1])
    assert accepted(p, panel)
    assert panel.press(FLIP_FLOP)
    wait_until(lambda: len(rec.calls) == 1)
    # Another writer on the channel (pyEfis, later) moves the seq on.
    database.write("COMCMD1", "41 SWAP")
    assert panel.press(FLIP_FLOP)
    wait_until(lambda: len(rec.calls) == 3)
    assert [v for _k, v in rec.calls] == ["1 SWAP", "41 SWAP", "42 SWAP"]


def _reads(value):
    return lambda key: (value, False, False, False, False, False)


@pytest.mark.parametrize(
    "on_bus, written",
    [
        ("", "1 SWAP"),            # nothing written yet
        ("9 SWAP", "10 SWAP"),
        ("-3 SWAP", "4 SWAP"),     # FPLCMDACK's rejection sign, if one ever lands here
        ("garbage", "1 SWAP"),
        (None, "1 SWAP"),
        ("2147483647 SWAP", "1 SWAP"),  # past the top of an int32 seq
    ],
)
def test_command_line_seq(on_bus, written):
    assert command_line(_reads(on_bus), "COMCMD1", "SWAP") == written


@pytest.mark.parametrize(
    "press",
    [
        {"command": "COMCMD1"},
        {"command": "COMCMD1", "verb": ""},
        {"command": "COMCMD1", "verb": "swap"},
        {"command": "COMCMD1", "verb": "SWAP  NOW"},  # words one space apart
        {"command": "COMCMD1", "verb": " SWAP"},
        {"command": "COMCMD1", "verb": "SWAP {S}"},
        {"command": "COMCMD1", "verb": 3},
        {"command": "COMCMD1", "verb": "SWAP", "value": 1},
    ],
)
def test_a_malformed_command_press_is_refused(press):
    with pytest.raises(PageError):
        Page({"keys": [{"id": 1, "label": "X", "press": press}]})


def test_plugin_refuses_a_command_on_a_non_str_key(database, tmp_path):
    path = tmp_path / "page.yaml"
    path.write_text(
        yaml.safe_dump(
            {"keys": [{"id": 1, "label": "X",
                       "press": {"command": "COMSTDFREQSET1", "verb": "SWAP"}}]}
        )
    )
    with pytest.raises(plugin_base.PluginFail):
        tessera.Plugin("tessera", {"port": "/dev/null", "page": str(path)}, {})
