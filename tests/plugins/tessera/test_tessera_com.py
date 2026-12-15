"""The Tessera COM page against the scripted panel (TESS6, AER-7228; TESS6f,
AER-7528).

One page for both COM radios (database/com_radio.yaml), a row each.  Every
value is the radio's report; a press only asks: FLIP-FLOP writes "<seq> SWAP"
to COMCMDd, and COMd STANDBY pulses pyEfis's standby-focus button, which
gives the knob to that standby frequency.  The page never writes a
frequency.  The plugin runs on its own thread with the real database and
real pyserial, talking to panel.py over a pty.
"""

import time

import pytest

import yaml

import fixgw.plugin as plugin_base
import fixgw.plugins.tessera as tessera
from fixgw.plugins.tessera.page import BAD_TEXT, OLD_COLOR, Page, PageError, command_line

from tests.waiting import wait_until

from .test_tessera import Recorder, accepted, fast, rig, tile  # noqa: F401

PAGE = "src/fixgw/config/tessera/com.yaml"

# The shipped page, key by key, for radio 1 in row 1 (keys 1 to 6); radio 2 is
# the same six keys down, in row 2 (keys 7 to 12): (key id in row 1, label,
# the key shown, its text for the value FRESH gives it).  Pinned by hand, so a
# reshuffle shows up here.  Key 6 of each row is spare.
SHOWN = [
    (1, "COM{} ACTIVE", "COMACTFREQ{}", "121.500"),
    (3, "COM{} STANDBY", "COMSTDFREQ{}", "118.005"),
    (4, "VOLUME", "COMRXVOL{}", "7"),
    (5, "SQUELCH", "COMSQUELCH{}", "3"),
]
FRESH = {
    "COMACTFREQ{}": 121.5,
    "COMSTDFREQ{}": 118.005,
    "COMRXVOL{}": 7.0,
    "COMSQUELCH{}": 3.0,
}
ROW = 6  # keys per row


def key(n, row1_id):
    """Radio n's key: row1_id in row 1, the same place in row 2 for radio 2."""
    return row1_id + (n - 1) * ROW


def active(n):
    return key(n, 1)


def flip_flop(n):
    return key(n, 2)


def standby(n):
    return key(n, 3)


def report(database, n, **changes):
    """The radio's report: every shown key written fresh."""
    values = {k.format(n): v for k, v in FRESH.items()}
    values.update(changes)
    for name, value in values.items():
        database.get_raw_item(name).set(value, old=False, bad=False, fail=False)


def test_shipped_page_has_exactly_the_keys_we_specify(database):
    page = Page.load(PAGE)
    assert page.name == "COM"
    shown = [(k.id, k.label, k.show) for k in page.keys if k.show]
    assert shown == [
        (key(n, i), label.format(n), name.format(n))
        for n in (1, 2)
        for i, label, name, _t in SHOWN
    ]
    presses = {k.id: k.press for k in page.keys if k.press}
    assert presses == {
        flip_flop(1): ("command", "COMCMD1", "SWAP"),
        standby(1): ("pulse", "TSBTN151", None),
        flip_flop(2): ("command", "COMCMD2", "SWAP"),
        standby(2): ("pulse", "TSBTN152", None),
        18: ("pulse", "SYSMENU", None),
    }
    # Row 3 is spare bar MENU, and the last key of each radio's row.
    assert sorted(k.id for k in page.keys) == [1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 18]
    # The rail gives the knob to COM1 standby; a tap on COM2 STANDBY moves it.
    assert page.focus == "TSBTN151"
    for name in page.named_keys():
        database.get_raw_item(name)
    for name in page.pulsed_keys():
        assert database.get_raw_item(name).typestring == "bool"


def test_the_names_and_lamps_are_not_on_the_head():
    """Bill, 2026-12-06: the names and the TX and RX lamps make room for both
    radios on one page.  They stay on the bus and on pyEfis's com_radio."""
    shown = set(Page.load(PAGE).shown_keys())
    for n in (1, 2):
        for name in ("COMACTNAME", "COMSTDNAME", "COMACTTX", "COMACTRX", "COMSTDRX"):
            assert name + str(n) not in shown


def test_the_page_never_writes_a_frequency():
    """The radio's report is the only source of the values; the page writes
    the swap requests, the focus buttons and the menu, nothing else."""
    page = Page.load(PAGE)
    assert page.written_keys() == sorted(
        ["COMCMD1", "COMCMD2", "TSBTN151", "TSBTN152", "SYSMENU"]
    )
    assert not set(page.written_keys()) & set(page.shown_keys())


def test_every_key_shows_the_radios_report(rig, database):
    report(database, 1)
    report(database, 2, COMACTFREQ2=124.1, COMSTDFREQ2=119.25)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    texts = {2: {"121.500": "124.100", "118.005": "119.250"}}
    for n in (1, 2):
        for i, label, _name, text in SHOWN:
            t = tile(panel, key(n, i))
            text = texts.get(n, {}).get(text, text)
            assert (t["label"], t["gauge"]["t"]) == (label.format(n), text), (n, i)


@pytest.mark.parametrize("n", [1, 2])
def test_flip_flop_asks_and_the_page_follows_the_radio(rig, database, n):
    report(database, 1)
    report(database, 2)
    rec = Recorder()
    for name in ("COMCMD1", "COMCMD2", "COMACTFREQ{}".format(n), "COMSTDFREQ{}".format(n)):
        database.callback_add("test", name, rec, None)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    assert panel.press(flip_flop(n))
    wait_until(lambda: ("ok", flip_flop(n)) in panel.feedback)
    # The press is a command to its own radio, "<seq> SWAP", and no frequency
    # is written.
    assert rec.calls == [("COMCMD{}".format(n), "1 SWAP")]
    assert tile(panel, active(n))["gauge"]["t"] == "121.500"
    assert tile(panel, standby(n))["gauge"]["t"] == "118.005"
    # The radio swaps and reports it; its row follows, and the other row
    # stays as its radio reports.
    report(database, n, **{"COMACTFREQ{}".format(n): 118.005, "COMSTDFREQ{}".format(n): 121.5})
    wait_until(lambda: tile(panel, active(n))["gauge"]["t"] == "118.005")
    wait_until(lambda: tile(panel, standby(n))["gauge"]["t"] == "121.500")
    other = 3 - n
    assert tile(panel, active(other))["gauge"]["t"] == "121.500"
    assert tile(panel, standby(other))["gauge"]["t"] == "118.005"


def test_a_refused_swap_changes_nothing(rig, database):
    report(database, 1)
    report(database, 2)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    assert panel.press(flip_flop(1))
    wait_until(lambda: ("ok", flip_flop(1)) in panel.feedback)
    report(database, 1)  # the radio reports the same frequencies again
    assert tile(panel, active(1))["gauge"]["t"] == "121.500"
    assert tile(panel, standby(1))["gauge"]["t"] == "118.005"


@pytest.mark.parametrize("n", [1, 2])
def test_a_tap_on_standby_gives_the_knob_to_it(rig, database, n):
    report(database, 1)
    report(database, 2)
    rec = Recorder()
    for name in ("TSBTN151", "TSBTN152", "COMSTDFREQ{}".format(n), "COMSTDFREQSET{}".format(n)):
        database.callback_add("test", name, rec, None)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    assert panel.press(standby(n))
    wait_until(lambda: ("ok", standby(n)) in panel.feedback)
    focus = "TSBTN15{}".format(n)
    assert rec.calls == [(focus, True), (focus, False)]


def test_a_rail_tap_gives_the_knob_to_com1_standby(rig, database):
    report(database, 1)
    report(database, 2)
    p, panel = rig(pages=[("src/fixgw/config/tessera/page.yaml", None), (PAGE, "lc:e142")])
    assert accepted(p, panel) and wait_until(lambda: p.thread.rail_ok and panel.rail)
    rec = Recorder()
    for name in ("TSBTN151", "TSBTN152"):
        database.callback_add("test", name, rec, None)
    panel.tap_rail(1)
    wait_until(lambda: panel.context["page"] == "COM")
    wait_until(lambda: rec.calls == [("TSBTN151", True), ("TSBTN151", False)])
    # A press runs a key of the page the panel last accepted, so wait for the
    # panel's answer to the COM page before pressing its key.
    wait_until(lambda: p.thread.acked_page == 1)
    # COM2 STANDBY moves the knob to radio 2.
    assert panel.press(standby(2))
    wait_until(lambda: len(rec.calls) == 4)
    assert rec.calls[2:] == [("TSBTN152", True), ("TSBTN152", False)]


@pytest.mark.parametrize("n", [1, 2])
def test_the_knobs_tune_shows_when_the_radio_reports_it(rig, database, n):
    """pyEfis's knob writes COMSTDFREQSETd; the page shows COMSTDFREQd, so
    a tune shows only once the radio has taken it, and only in its row."""
    report(database, 1)
    report(database, 2)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    database.write("COMSTDFREQSET{}".format(n), 127850)
    time.sleep(0.3)  # Behaviour under test: the request alone must show nothing.
    assert tile(panel, standby(n))["gauge"]["t"] == "118.005"
    report(database, n, **{"COMSTDFREQ{}".format(n): 127.85})
    wait_until(lambda: tile(panel, standby(n))["gauge"]["t"] == "127.850")
    assert tile(panel, standby(3 - n))["gauge"]["t"] == "118.005"


@pytest.mark.parametrize("n", [1, 2])
def test_a_silent_radio_goes_amber_then_dashes(rig, database, n):
    report(database, 1)
    report(database, 2)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    name = "COMACTFREQ{}".format(n)
    database.get_raw_item(name).set(121.5, old=True)
    wait_until(lambda: tile(panel, active(n))["color"] == OLD_COLOR)
    assert tile(panel, active(n))["gauge"]["t"] == "121.500"  # still shown, in amber
    assert tile(panel, active(3 - n))["color"] != OLD_COLOR
    database.get_raw_item(name).set(121.5, fail=True)
    wait_until(lambda: tile(panel, active(n))["gauge"]["t"] == BAD_TEXT)


# -- the FLIP-FLOP command (Bill's ruling on AER-7243: COMCMDd, as FPLCMD) ----


def test_each_press_takes_the_next_seq_from_the_bus(rig, database):
    report(database, 1)
    rec = Recorder()
    database.callback_add("test", "COMCMD1", rec, None)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    assert panel.press(flip_flop(1))
    wait_until(lambda: len(rec.calls) == 1)
    # Another writer on the channel (pyEfis, later) moves the seq on.
    database.write("COMCMD1", "41 SWAP")
    assert panel.press(flip_flop(1))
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
