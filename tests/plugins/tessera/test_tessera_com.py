"""The Tessera COM pages against the scripted panel (TESS6, AER-7228).

One page per COM radio (database/com_radio.yaml).  Every value is the
radio's report; a press only asks: FLIP-FLOP pulses COMSWAPd, and STANDBY
pulses pyEfis's standby-focus button, which gives the knob to the standby
frequency.  The page never writes a frequency.  The plugin runs on its own
thread with the real database and real pyserial, talking to panel.py over a
pty.
"""

import time

import pytest

from fixgw.plugins.tessera.page import BAD_TEXT, OLD_COLOR, Page

from .test_tessera import Recorder, accepted, fast, rig, tile, wait_for  # noqa: F401

PAGES = {1: "src/fixgw/config/tessera/com1.yaml",
         2: "src/fixgw/config/tessera/com2.yaml"}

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
        FLIP_FLOP: ("pulse", "COMSWAP{}".format(n), None),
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
        ["COMSWAP{}".format(n), "TSBTN15{}".format(n), "SYSMENU"]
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
    for key in ("COMSWAP1", "COMACTFREQ1", "COMSTDFREQ1"):
        database.callback_add("test", key, rec, None)
    p, panel = rig(page=PAGES[1])
    assert accepted(p, panel)
    assert panel.press(FLIP_FLOP)
    assert wait_for(lambda: ("ok", FLIP_FLOP) in panel.feedback)
    # The press is a request: True then False, and no frequency written.
    assert rec.calls == [("COMSWAP1", True), ("COMSWAP1", False)]
    assert tile(panel, 1)["gauge"]["t"] == "121.500"
    assert tile(panel, 4)["gauge"]["t"] == "118.005"
    # The radio swaps and reports it; the page follows.
    report(database, 1, COMACTFREQ1=118.005, COMSTDFREQ1=121.5)
    assert wait_for(lambda: tile(panel, 1)["gauge"]["t"] == "118.005")
    assert wait_for(lambda: tile(panel, 4)["gauge"]["t"] == "121.500")


def test_a_refused_swap_changes_nothing(rig, database):
    report(database, 1)
    p, panel = rig(page=PAGES[1])
    assert accepted(p, panel)
    assert panel.press(FLIP_FLOP)
    assert wait_for(lambda: ("ok", FLIP_FLOP) in panel.feedback)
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
    assert wait_for(lambda: ("ok", STANDBY) in panel.feedback)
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
    assert wait_for(lambda: tile(panel, 4)["gauge"]["t"] == "127.850")


def test_a_silent_radio_goes_amber_then_dashes(rig, database):
    report(database, 1)
    p, panel = rig(page=PAGES[1])
    assert accepted(p, panel)
    database.get_raw_item("COMACTFREQ1").set(121.5, old=True)
    assert wait_for(lambda: tile(panel, 1)["color"] == OLD_COLOR)
    assert tile(panel, 1)["gauge"]["t"] == "121.500"  # still shown, in amber
    database.get_raw_item("COMACTFREQ1").set(121.5, fail=True)
    assert wait_for(lambda: tile(panel, 1)["gauge"]["t"] == BAD_TEXT)

