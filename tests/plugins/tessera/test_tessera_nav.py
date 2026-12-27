"""The Tessera NAV page against the scripted panel (NAVR2, AER-7760).

One page for both NAV radios (doc/nav_radio_keys.md, NAVR1), a row each, laid
out as the COM page.  Every value is the radio's report; a press only asks:
FLIP-FLOP writes "<seq> SWAP" to NAVCMDn, and NAVn STANDBY pulses pyEfis's
nav-standby-focus button, which gives the knob to that standby frequency.
IDENT is the decoded ident, blank while no station is received.  NAVn CRS
shows the radio's course, NAVnCRS, and a tap pulses pyEfis's nav-crs-focus
button (TESSCRS1).  The page never writes a frequency or a course.  The plugin runs on its own thread with the real
database and real pyserial, talking to panel.py over a pty.
"""

import time

import pytest

from fixgw.plugins.tessera.page import (
    BAD_COLOR,
    BAD_TEXT,
    OLD_COLOR,
    VALUE_COLOR,
    Page,
    PageError,
)

from tests.waiting import wait_until

from .test_tessera import SPIKE_PAGE, Recorder, accepted, fast, rig, tile  # noqa: F401

PAGE = "src/fixgw/config/tessera/nav.yaml"

# The shipped page, key by key, for radio 1 in row 1 (keys 1 to 6); radio 2 is
# the same keys down, in row 2 (keys 7 to 12): (key id in row 1, label, the
# key shown, its text for the value FRESH gives it).  Pinned by hand, so a
# reshuffle shows up here.  Key 6 of each row is spare.
SHOWN = [
    (1, "NAV{} ACTIVE", "NAV{}FREQ", "113.80"),
    (3, "NAV{} STANDBY", "NAV{}STDFREQ", "114.90"),
    (4, "IDENT", "NAV{}ID", "GVO"),
    (5, "NAV{} CRS", "NAV{}CRS", "077"),
]
FRESH = {
    "NAV{}FREQ": 113.8,
    "NAV{}STDFREQ": 114.9,
    "NAV{}ID": "GVO",
    "NAV{}CRS": 77.0,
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


def ident(n):
    return key(n, 4)


def course(n):
    return key(n, 5)


def report(database, n, **changes):
    """The radio's report: every shown key written fresh, the ident bad when
    empty, as a receiver writes it while no station is received."""
    values = {k.format(n): v for k, v in FRESH.items()}
    values.update(changes)
    for name, value in values.items():
        bad = name.endswith("ID") and value == ""
        database.get_raw_item(name).set(value, old=False, bad=bad, fail=False)


def test_shipped_page_has_exactly_the_keys_we_specify(database):
    page = Page.load(PAGE)
    assert page.name == "NAV"
    shown = [(k.id, k.label, k.show) for k in page.keys if k.show]
    assert shown == [
        (key(n, i), label.format(n), name.format(n))
        for n in (1, 2)
        for i, label, name, _t in SHOWN
    ]
    presses = {k.id: k.press for k in page.keys if k.press}
    assert presses == {
        flip_flop(1): ("command", "NAVCMD1", "SWAP"),
        standby(1): ("pulse", "TSBTN164", None),
        course(1): ("pulse", "TSBTN169", None),
        flip_flop(2): ("command", "NAVCMD2", "SWAP"),
        standby(2): ("pulse", "TSBTN165", None),
        course(2): ("pulse", "TSBTN170", None),
        18: ("pulse", "SYSMENU", None),
    }
    # Row 3 is spare bar MENU, and key 6 of each radio's row.
    assert sorted(k.id for k in page.keys) == [1, 2, 3, 4, 5, 7, 8, 9, 10, 11, 18]
    # The courses read as pyEfis reads them, north 360.
    assert {k.id: k.format for k in page.keys if k.show and "CRS" in k.show} == {
        course(1): "heading", course(2): "heading"}
    # Only the idents are blank while empty; a frequency of 0 is a value.
    assert [k.id for k in page.keys if k.blank_if_empty] == [ident(1), ident(2)]
    # The rail gives the knob to NAV1 standby; a tap on NAV2 STANDBY moves it.
    assert page.focus == "TSBTN164"
    for name in page.named_keys():
        database.get_raw_item(name)
    for name in page.pulsed_keys():
        assert database.get_raw_item(name).typestring == "bool"


def test_the_page_writes_only_the_swaps_the_focus_buttons_and_the_menu():
    """The radio's report is the only source of the values: no frequency,
    no request key.  The course is shown, never written: pyEfis's knob
    writes it."""
    page = Page.load(PAGE)
    assert page.written_keys() == sorted(
        ["NAVCMD1", "NAVCMD2", "TSBTN164", "TSBTN165", "TSBTN169", "TSBTN170",
         "SYSMENU"]
    )
    assert not set(page.written_keys()) & set(page.shown_keys())
    named = set(page.named_keys())
    for n in (1, 2):
        for name in ("NAV%dFREQSET", "NAV%dSTDFREQSET"):
            assert name % n not in named
        assert "NAV%dCRS" % n in page.shown_keys()


def test_every_key_shows_the_radios_report(rig, database):
    report(database, 1)
    report(database, 2, NAV2FREQ=110.3, NAV2STDFREQ=108.0, NAV2ID="IGVO",
           NAV2CRS=200.0)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    texts = {2: {"113.80": "110.30", "114.90": "108.00", "GVO": "IGVO", "077": "200"}}
    for n in (1, 2):
        for i, label, _name, text in SHOWN:
            t = tile(panel, key(n, i))
            text = texts.get(n, {}).get(text, text)
            assert (t["label"], t["gauge"]["t"], t["color"]) == (
                label.format(n), text, VALUE_COLOR), (n, i)


@pytest.mark.parametrize("n", [1, 2])
def test_flip_flop_asks_and_the_page_follows_the_radio(rig, database, n):
    report(database, 1)
    report(database, 2)
    rec = Recorder()
    for name in ("NAVCMD1", "NAVCMD2", "NAV{}FREQ".format(n), "NAV{}STDFREQ".format(n)):
        database.callback_add("test", name, rec, None)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    assert panel.press(flip_flop(n))
    wait_until(lambda: ("ok", flip_flop(n)) in panel.feedback)
    # The press is a command to its own radio, "<seq> SWAP", and no frequency
    # is written.
    assert rec.calls == [("NAVCMD{}".format(n), "1 SWAP")]
    assert tile(panel, active(n))["gauge"]["t"] == "113.80"
    assert tile(panel, standby(n))["gauge"]["t"] == "114.90"
    # The radio swaps and reports it, with the new station's ident; its row
    # follows, and the other row stays as its radio reports.
    report(database, n, **{"NAV{}FREQ".format(n): 114.9,
                           "NAV{}STDFREQ".format(n): 113.8,
                           "NAV{}ID".format(n): "RZS"})
    wait_until(lambda: tile(panel, active(n))["gauge"]["t"] == "114.90")
    wait_until(lambda: tile(panel, standby(n))["gauge"]["t"] == "113.80")
    wait_until(lambda: tile(panel, ident(n))["gauge"]["t"] == "RZS")
    other = 3 - n
    assert tile(panel, active(other))["gauge"]["t"] == "113.80"
    assert tile(panel, standby(other))["gauge"]["t"] == "114.90"
    assert tile(panel, ident(other))["gauge"]["t"] == "GVO"


def test_each_press_takes_the_next_seq_from_the_bus(rig, database):
    report(database, 1)
    rec = Recorder()
    database.callback_add("test", "NAVCMD1", rec, None)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    assert panel.press(flip_flop(1))
    wait_until(lambda: len(rec.calls) == 1)
    # Another writer on the channel (pyEfis's nav_radio) moves the seq on.
    database.write("NAVCMD1", "41 SWAP")
    assert panel.press(flip_flop(1))
    wait_until(lambda: len(rec.calls) == 3)
    assert [v for _k, v in rec.calls] == ["1 SWAP", "41 SWAP", "42 SWAP"]


@pytest.mark.parametrize("n", [1, 2])
def test_a_tap_on_standby_gives_the_knob_to_it(rig, database, n):
    report(database, 1)
    report(database, 2)
    rec = Recorder()
    for name in ("TSBTN164", "TSBTN165", "NAV{}STDFREQ".format(n),
                 "NAV{}STDFREQSET".format(n)):
        database.callback_add("test", name, rec, None)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    assert panel.press(standby(n))
    wait_until(lambda: ("ok", standby(n)) in panel.feedback)
    focus = "TSBTN16{}".format(3 + n)
    assert rec.calls == [(focus, True), (focus, False)]


@pytest.mark.parametrize("n", [1, 2])
def test_a_tap_on_crs_gives_the_knob_to_that_course(rig, database, n):
    """TESSCRS1: NAVn CRS pulses pyEfis's navn-crs-focus button (TSBTN169,
    TSBTN170) and writes nothing else, the course least of all."""
    report(database, 1)
    report(database, 2)
    rec = Recorder()
    for name in ("TSBTN164", "TSBTN165", "TSBTN169", "TSBTN170",
                 "NAV1CRS", "NAV2CRS"):
        database.callback_add("test", name, rec, None)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    assert panel.press(course(n))
    wait_until(lambda: ("ok", course(n)) in panel.feedback)
    focus = "TSBTN{}".format(168 + n)
    assert rec.calls == [(focus, True), (focus, False)]


@pytest.mark.parametrize("n", [1, 2])
def test_the_knobs_course_shows_in_its_row(rig, database, n):
    """pyEfis's knob (or the HSI's CRS, or the sim) writes NAVnCRS; the
    page shows it in that radio's row only."""
    report(database, 1)
    report(database, 2)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    database.write("NAV{}CRS".format(n), 45.0)
    wait_until(lambda: tile(panel, course(n))["gauge"]["t"] == "045")
    assert tile(panel, course(n))["color"] == VALUE_COLOR
    assert tile(panel, course(3 - n))["gauge"]["t"] == "077"


@pytest.mark.parametrize(
    "deg, text",
    [(0.0, "360"), (0.2, "360"), (359.6, "360"), (0.6, "001"), (5.0, "005"),
     (77.4, "077"), (359.4, "359")],
)
def test_the_course_reads_as_on_the_glass(rig, database, deg, text):
    """pyEfis's one heading formatter (BRF6): the nearest degree, three
    digits, north 360, so the head and the radio show one number."""
    report(database, 1, NAV1CRS=deg)
    report(database, 2)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    assert tile(panel, course(1))["gauge"]["t"] == text


def test_a_failed_course_is_dashes(rig, database):
    report(database, 1)
    report(database, 2)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    database.get_raw_item("NAV1CRS").set(77.0, fail=True)
    wait_until(lambda: tile(panel, course(1))["gauge"]["t"] == BAD_TEXT)
    assert tile(panel, course(1))["color"] == BAD_COLOR
    assert tile(panel, course(2))["gauge"]["t"] == "077"


def test_a_rail_tap_gives_the_knob_to_nav1_standby(rig, database):
    report(database, 1)
    report(database, 2)
    p, panel = rig(pages=[(SPIKE_PAGE, None), (PAGE, "lc:e09b")])
    assert accepted(p, panel) and wait_until(lambda: p.thread.rail_ok and panel.rail)
    rec = Recorder()
    for name in ("TSBTN164", "TSBTN165"):
        database.callback_add("test", name, rec, None)
    panel.tap_rail(1)
    wait_until(lambda: panel.context["page"] == "NAV")
    wait_until(lambda: rec.calls == [("TSBTN164", True), ("TSBTN164", False)])
    # A press runs a key of the page the panel last accepted, so wait for the
    # panel's answer to the NAV page before pressing its key.
    wait_until(lambda: p.thread.acked_page == 1)
    # NAV2 STANDBY moves the knob to radio 2.
    assert panel.press(standby(2))
    wait_until(lambda: len(rec.calls) == 4)
    assert rec.calls[2:] == [("TSBTN165", True), ("TSBTN165", False)]


@pytest.mark.parametrize("n", [1, 2])
def test_the_knobs_tune_shows_when_the_radio_reports_it(rig, database, n):
    """pyEfis's knob writes NAVnSTDFREQSET; the page shows NAVnSTDFREQ, so
    a tune shows only once the radio has taken it, and only in its row."""
    report(database, 1)
    report(database, 2)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    database.write("NAV{}STDFREQSET".format(n), 116850)
    time.sleep(0.3)  # Behaviour under test: the request alone must show nothing.
    assert tile(panel, standby(n))["gauge"]["t"] == "114.90"
    report(database, n, **{"NAV{}STDFREQ".format(n): 116.85})
    wait_until(lambda: tile(panel, standby(n))["gauge"]["t"] == "116.85")
    assert tile(panel, standby(3 - n))["gauge"]["t"] == "114.90"


def test_a_tune_made_in_the_sim_shows(rig, database):
    """The radio's report is the page's, whoever tuned it: a tune made in
    the sim (or on the glass) shows as one made from the knob."""
    report(database, 1)
    report(database, 2)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    report(database, 1, NAV1FREQ=110.9, NAV1ID="")
    wait_until(lambda: tile(panel, active(1))["gauge"]["t"] == "110.90")
    report(database, 1, NAV1FREQ=110.9, NAV1ID="ITUS")
    wait_until(lambda: tile(panel, ident(1))["gauge"]["t"] == "ITUS")


# -- IDENT: the decoded ident, blank while no station is received -------------


@pytest.mark.parametrize("n", [1, 2])
def test_no_station_is_blank_not_a_failure(rig, database, n):
    """NAVR1: the receiver writes NAVnID empty and bad while no station is
    received.  That is not a failure, so IDENT is blank, never red dashes,
    as on pyEfis's nav_radio; the frequencies stay as reported."""
    report(database, 1)
    report(database, 2)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    report(database, n, **{"NAV{}ID".format(n): ""})
    wait_until(lambda: tile(panel, ident(n))["gauge"]["t"] == "")
    assert tile(panel, ident(n))["color"] == VALUE_COLOR
    assert tile(panel, active(n))["gauge"]["t"] == "113.80"
    assert tile(panel, ident(3 - n))["gauge"]["t"] == "GVO"
    # A station is received again: its ident shows.
    report(database, n)
    wait_until(lambda: tile(panel, ident(n))["gauge"]["t"] == "GVO")


def test_a_failed_or_silent_receivers_ident(rig, database):
    """A failed ident is dashes, as any failed value; a receiver that went
    silent leaves the last ident in amber, and one that never decodes (the
    SDR VOR) leaves it blank in amber."""
    report(database, 1)
    report(database, 2)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    item = database.get_raw_item("NAV1ID")
    item.set("", bad=True, fail=True)
    wait_until(lambda: tile(panel, ident(1))["gauge"]["t"] == BAD_TEXT)
    assert tile(panel, ident(1))["color"] == BAD_COLOR
    item.set("GVO", old=True, bad=False, fail=False)
    wait_until(lambda: tile(panel, ident(1))["color"] == OLD_COLOR)
    assert tile(panel, ident(1))["gauge"]["t"] == "GVO"
    item.set("", old=True, bad=True, fail=False)
    wait_until(lambda: tile(panel, ident(1))["gauge"]["t"] == "")
    assert tile(panel, ident(1))["color"] == OLD_COLOR
    # A bad ident that is not empty is not "no station": dashes.
    item.set("G?O", old=False, bad=True, fail=False)
    wait_until(lambda: tile(panel, ident(1))["gauge"]["t"] == BAD_TEXT)


@pytest.mark.parametrize("n", [1, 2])
def test_a_silent_radio_goes_amber_then_dashes(rig, database, n):
    report(database, 1)
    report(database, 2)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    name = "NAV{}FREQ".format(n)
    database.get_raw_item(name).set(113.8, old=True)
    wait_until(lambda: tile(panel, active(n))["color"] == OLD_COLOR)
    assert tile(panel, active(n))["gauge"]["t"] == "113.80"  # still shown, in amber
    assert tile(panel, active(3 - n))["color"] != OLD_COLOR
    database.get_raw_item(name).set(113.8, fail=True)
    wait_until(lambda: tile(panel, active(n))["gauge"]["t"] == BAD_TEXT)


@pytest.mark.parametrize(
    "entry",
    [
        {"id": 1, "label": "X", "show": "NAV1ID", "blank_if_empty": "yes"},
        {"id": 1, "label": "X", "show": "NAV1ID", "blank_if_empty": 1},
        {"id": 1, "label": "X", "text": "GVO", "blank_if_empty": True},
        {"id": 1, "text": "ON", "press": {"pulse": "TSBTN164", "from": "NAV1ID"},
         "blank_if_empty": True},
    ],
)
def test_a_malformed_blank_if_empty_is_refused(entry):
    with pytest.raises(PageError):
        Page({"keys": [entry]})
