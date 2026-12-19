"""The Tessera transponder view of the NAV page (XPDR2, AER-8475).

doc/transponder_control_spec.md sections 5 and 11; the keys are
doc/transponder_keys.md (XPDR1).  Every lamp and value is the transponder's
report; a press only writes an XPDRCMD verb.  The code is entered on the
head and sent whole, one "<seq> CODE dddd" on the fourth digit, never a
digit at a time (AIM 4-1-20.e.1).  The digits show in the edit colour until
the fourth; the code sent shows until the report matches it or 2 s pass.
Backspace and a long-press clear edit the digits; 10 s without an edit, or a
rail tap, drops them.
"""

import pytest

import fixgw.plugins.tessera.page as page_module
from fixgw.plugins.tessera.page import (
    BAD_COLOR,
    BAD_TEXT,
    CAUTION_COLOR,
    EDIT_COLOR,
    ENTRY_DROP_S,
    GREY,
    OLD_COLOR,
    SETTLE_S,
    VALUE_COLOR,
    Page,
    PageError,
)

from tests.waiting import wait_until

from .test_tessera import Recorder, accepted, fast, rig, tile  # noqa: F401

PAGE = "src/fixgw/config/tessera/nav.yaml"
GREEN = "#00FF00"

# The XPDR view's keys (spec section 11).
CODE, IDENT, VFR, CLR = 1, 2, 3, 4
STBY, ON, ALT, OFF = 5, 6, 7, 8
MODES = {STBY: 1, ON: 2, ALT: 3, OFF: 0}  # each mode key's XPDRMODE


def digit(d):
    """The key for digit d, 0 to 7: keys 9 to 16."""
    return 9 + d


REPORTED = 17
MENU = 18
NAV_XPDR = 13  # the code on the NAV view; a press opens the XPDR view

FRESH = {
    "XPDRCODE": 1200,
    "XPDRMODE": 3,
    "XPDRREPLY": False,
    "XPDRIDENT": False,
    "XPDRSPECIAL": 0,
    "XPDRCMD": "",
}


class Bus:
    """The bus as Page reads it: (value, annunciate, old, bad, fail, secfail)."""

    def __init__(self, **values):
        self.values = dict(FRESH, **values)
        self.flags = {}

    def set(self, key, value=None, **flags):
        if value is not None:
            self.values[key] = value
        self.flags[key] = flags

    def __call__(self, key):
        f = self.flags.get(key, {})
        return (
            self.values.get(key, 0),
            False,
            f.get("old", False),
            f.get("bad", False),
            f.get("fail", False),
            False,
        )


class Head:
    """The page on one head: its state, the bus and a clock."""

    def __init__(self, bus=None):
        self.page = Page.load(PAGE)
        self.bus = bus or Bus()
        self.state = self.page.initial_state()
        self.now = 100.0
        self.sent = []
        self.press(NAV_XPDR)
        assert self.state.view == "XPDR"

    def render(self):
        self.page.expire(self.state, self.now, self.bus)
        return self.page.render(self.bus, self.state)

    def tiles(self):
        return {t["id"]: t for t in self.render()[0]}

    def look(self, key_id):
        t = self.tiles()[key_id]
        return t["gauge"]["t"], t["color"], t["label"]

    def press(self, key_id, hold=False):
        """(writes, changed); every write also goes on the bus, as the
        plugin's db_write does."""
        shown = self.render()[1]
        writes, changed = self.page.press(
            key_id, self.bus, shown, self.state, now=self.now, hold=hold
        )
        for key, value in writes:
            self.bus.values[key] = value
            self.sent.append(value.split(" ", 1)[1])
        return writes, changed

    def enter(self, code):
        for d in code:
            self.press(digit(int(d)))


# -- the page file -------------------------------------------------------------


def test_the_xpdr_view_has_the_spec_layout(database):
    page = Page.load(PAGE)
    assert page.views == ["NAV", "XPDR"]
    keys = page._by_view["XPDR"]
    assert sorted(keys) == list(range(1, 19))
    assert keys[CODE].show == "XPDRCODE" and keys[CODE].entry
    assert keys[CODE].annunciate[0] == "XPDRSPECIAL"
    assert keys[IDENT].lamp == ("XPDRIDENT", None)
    assert keys[IDENT].press == ("command", "XPDRCMD", "IDENT")
    assert keys[VFR].press == ("command", "XPDRCMD", "VFR")
    assert keys[CLR].press == ("entry", None, "back")
    for key_id, mode in MODES.items():
        assert keys[key_id].lamp == ("XPDRMODE", mode)
    assert [keys[k].press for k in (STBY, ON, ALT, OFF)] == [
        ("command", "XPDRCMD", "MODE STBY"),
        ("command", "XPDRCMD", "MODE ON"),
        ("command", "XPDRCMD", "MODE ALT"),
        ("command", "XPDRCMD", "MODE OFF"),
    ]
    assert [keys[digit(d)].press for d in range(8)] == [
        ("digit", None, d) for d in range(8)
    ]
    assert keys[REPORTED].show == "XPDRMODE" and keys[REPORTED].ring == "XPDRREPLY"
    assert keys[MENU].press == ("pulse", "SYSMENU", None)
    # The NAV view keeps its radios and gains the code on row 3.
    nav = page._by_view["NAV"]
    assert sorted(nav) == [1, 2, 3, 4, 7, 8, 9, 10, 13, 18]
    assert nav[NAV_XPDR].show == "XPDRCODE"
    assert nav[NAV_XPDR].press == ("view", None, "XPDR")
    for name in page.named_keys():
        database.get_raw_item(name)
    assert database.get_raw_item("XPDRCMD").typestring == "str"


def test_the_page_writes_only_xpdrcmd_of_the_transponder_keys():
    """The transponder's report is the only source: no head writes a code,
    a mode or a lamp."""
    page = Page.load(PAGE)
    xpdr = [k for k in page.written_keys() if k.startswith("XPDR")]
    assert xpdr == ["XPDRCMD"]
    assert "XPDRCMD" in page.command_keys()
    assert {"XPDRCODE", "XPDRMODE", "XPDRREPLY", "XPDRIDENT", "XPDRSPECIAL"} <= set(
        page.shown_keys()
    )


# -- entering a code -----------------------------------------------------------


def test_four_digits_send_the_code_once_and_none_before():
    head = Head()
    for n, d in enumerate("452"):
        writes, changed = head.press(digit(int(d)))
        assert writes == [] and changed
        assert head.look(CODE) == ("452"[: n + 1].ljust(4, "-"), EDIT_COLOR, "ENTER CODE")
    writes, _changed = head.press(digit(1))
    assert writes == [("XPDRCMD", "1 CODE 4521")]
    assert head.sent == ["CODE 4521"]
    # The next digit starts a new code; nothing more is sent.
    head.press(digit(7))
    assert head.sent == ["CODE 4521"]
    assert head.look(CODE) == ("7---", EDIT_COLOR, "ENTER CODE")


def test_the_seq_is_one_past_the_command_on_the_bus():
    head = Head(Bus(XPDRCMD="41 MODE ALT"))
    head.enter("0000")
    assert head.bus.values["XPDRCMD"] == "42 CODE 0000"


def test_an_emergency_code_is_sent_whole_and_never_refused():
    """7700 goes out as one CODE 7700: the transponder never passes through
    a code on the way, and the head asks no confirmation (spec 4.1, 5.3)."""
    head = Head()
    head.enter("7700")
    assert head.sent == ["CODE 7700"]


def test_backspace_takes_off_the_last_digit():
    head = Head()
    head.enter("45")
    assert head.press(CLR) == ([], True)
    assert head.look(CODE) == ("4---", EDIT_COLOR, "ENTER CODE")
    head.enter("632")
    assert head.sent == ["CODE 4632"]


def test_backspace_on_the_last_digit_shows_the_report():
    head = Head()
    head.enter("4")
    head.press(CLR)
    assert head.look(CODE) == ("1200", VALUE_COLOR, "CODE")


def test_backspace_with_no_digits_does_nothing():
    """A press that changes nothing flashes red."""
    head = Head()
    assert head.press(CLR) == ([], False)


def test_a_long_press_on_clr_clears_every_digit():
    head = Head()
    head.enter("456")
    assert head.press(CLR, hold=True) == ([], True)
    assert head.look(CODE) == ("1200", VALUE_COLOR, "CODE")
    head.enter("1234")
    assert head.sent == ["CODE 1234"]


def test_only_clr_asks_the_panel_for_a_long_press():
    """The firmware reports a long press only on a key whose layout says
    `hold` (tessera-deck ui.cpp build_keys); anywhere else it is a press."""
    tiles = Head().tiles()
    assert [i for i, t in tiles.items() if t.get("hold")] == [CLR]
    assert tiles[CLR]["hold"] is True


def test_a_long_press_anywhere_else_writes_nothing():
    head = Head()
    head.enter("45")
    for key_id in (IDENT, VFR, ALT, digit(3), CODE):
        assert head.press(key_id, hold=True) == ([], False)
    assert head.sent == []
    assert head.look(CODE)[0] == "45--"


def test_ten_seconds_without_an_edit_drops_the_digits():
    head = Head()
    head.enter("45")
    head.now += ENTRY_DROP_S - 0.1
    assert head.look(CODE)[0] == "45--"
    head.press(CLR)  # an edit restarts the time
    head.now += ENTRY_DROP_S - 0.1
    assert head.look(CODE)[0] == "4---"
    head.now += 0.1
    assert head.look(CODE) == ("1200", VALUE_COLOR, "CODE")
    head.enter("3")  # a fresh entry, not the dropped one
    assert head.look(CODE)[0] == "3---"
    assert head.sent == []


def test_the_code_sent_shows_until_the_report_matches():
    head = Head()
    head.enter("4521")
    assert head.look(CODE) == ("4521", EDIT_COLOR, "CODE SENT")
    head.now += 0.1
    head.bus.set("XPDRCODE", 4521)
    assert head.look(CODE) == ("4521", VALUE_COLOR, "CODE")
    assert head.state.sent is None


def test_a_pending_code_yields_to_the_report_after_two_seconds():
    """A refused code: the transponder still reports the old one, which the
    head shows again 2 s after the send."""
    head = Head()
    head.enter("4521")
    head.now += SETTLE_S - 0.1
    assert head.look(CODE) == ("4521", EDIT_COLOR, "CODE SENT")
    head.now += 0.1
    assert head.look(CODE) == ("1200", VALUE_COLOR, "CODE")


def test_a_stale_report_never_counts_as_the_code_sent():
    head = Head()
    head.enter("1200")  # the same code as the report, but old
    head.bus.set("XPDRCODE", old=True)
    assert head.look(CODE) == ("1200", EDIT_COLOR, "CODE SENT")
    head.now += SETTLE_S
    assert head.look(CODE) == ("1200", OLD_COLOR, "CODE")


def test_vfr_sends_vfr_and_drops_the_digits():
    head = Head()
    head.enter("45")
    writes, changed = head.press(VFR)
    assert head.sent == ["VFR"] and changed
    assert head.look(CODE) == ("1200", VALUE_COLOR, "CODE")


def test_a_rail_tap_drops_the_digits():
    """The plugin drops every page's entry on a rail tap (leaving the view)."""
    head = Head()
    head.enter("45")
    head.state.drop_entry()
    assert head.look(CODE) == ("1200", VALUE_COLOR, "CODE")


def test_other_presses_keep_the_digits():
    head = Head()
    head.enter("45")
    head.press(IDENT)
    head.press(ALT)
    assert head.sent == ["IDENT", "MODE ALT"]
    assert head.look(CODE)[0] == "45--"


def test_a_code_reads_as_four_octal_digits():
    head = Head(Bus(XPDRCODE=7))
    assert head.look(CODE)[0] == "0007"


# -- special codes -------------------------------------------------------------


@pytest.mark.parametrize(
    "code, special, color, word",
    [
        (1200, 0, VALUE_COLOR, "CODE"),
        (7500, 1, BAD_COLOR, "HIJACK"),
        (7600, 2, BAD_COLOR, "RADIO"),
        (7700, 3, BAD_COLOR, "EMERG"),
        (7777, 4, CAUTION_COLOR, "RESERVED"),
    ],
)
def test_xpdrspecial_is_annunciated_on_the_code(code, special, color, word):
    head = Head(Bus(XPDRCODE=code, XPDRSPECIAL=special))
    assert head.look(CODE) == ("%04d" % code, color, word)
    head.state.view = "NAV"  # the NAV view's code key
    nav_word = "XPDR" if special == 0 else word
    assert head.look(NAV_XPDR) == ("%04d" % code, color, nav_word)


@pytest.mark.parametrize("flag", ["old", "bad", "fail"])
def test_a_stale_xpdrspecial_is_neither_an_emergency_nor_none(flag):
    head = Head(Bus(XPDRCODE=7700, XPDRSPECIAL=3))
    head.bus.set("XPDRSPECIAL", **{flag: True})
    assert head.look(CODE) == ("7700", OLD_COLOR, "CODE")


def test_a_failed_code_shows_dashes():
    head = Head(Bus(XPDRCODE=7700, XPDRSPECIAL=3))
    head.bus.set("XPDRCODE", fail=True)
    head.bus.set("XPDRSPECIAL", fail=True)
    assert head.look(CODE) == (BAD_TEXT, BAD_COLOR, "CODE")


def test_the_digits_entered_hide_the_annunciation_until_dropped():
    head = Head(Bus(XPDRCODE=7700, XPDRSPECIAL=3))
    head.enter("12")
    assert head.look(CODE) == ("12--", EDIT_COLOR, "ENTER CODE")
    head.press(CLR, hold=True)
    assert head.look(CODE) == ("7700", BAD_COLOR, "EMERG")


# -- lamps ---------------------------------------------------------------------


@pytest.mark.parametrize("mode, lit", [(0, OFF), (1, STBY), (2, ON), (3, ALT), (4, None), (5, None)])
def test_each_mode_key_lights_from_the_reported_mode(mode, lit):
    """GND (4) and TEST (5) light no mode key; key 17 names them."""
    head = Head(Bus(XPDRMODE=mode))
    tiles = head.tiles()
    for key_id in MODES:
        t = tiles[key_id]
        if key_id == lit:
            assert (t["label"], t["color"], t["gauge"]["p"]) == ("ACTIVE", GREEN, 100)
        else:
            assert (t["label"], t["color"], t["gauge"]["p"]) == ("MODE", VALUE_COLOR, 0)
    names = {0: "OFF", 1: " STBY ", 2: "ON", 3: "ALT", 4: "GND", 5: " TEST "}
    assert tiles[REPORTED]["gauge"]["t"] == names[mode]


def test_a_mode_key_press_asks_and_the_lamp_waits_for_the_report():
    head = Head(Bus(XPDRMODE=3))
    head.press(STBY)
    assert head.sent == ["MODE STBY"]
    assert head.tiles()[STBY]["label"] == "MODE"
    head.bus.set("XPDRMODE", 1)
    assert head.tiles()[STBY]["label"] == "ACTIVE"
    assert head.tiles()[ALT]["label"] == "MODE"


@pytest.mark.parametrize("flag", ["old", "bad", "fail"])
def test_a_stale_mode_lights_nothing_and_a_mode_press_writes_nothing(flag):
    """A lamp key acts on what it shows: NO DATA takes no press, as every
    lamp on the head."""
    head = Head()
    head.bus.set("XPDRMODE", **{flag: True})
    tiles = head.tiles()
    for key_id in MODES:
        assert (tiles[key_id]["label"], tiles[key_id]["color"]) == ("NO DATA", GREY)
    assert head.press(ALT) == ([], False)
    reported = tiles[REPORTED]
    if flag == "old":
        assert (reported["gauge"]["t"], reported["color"]) == ("ALT", OLD_COLOR)
    else:
        assert (reported["gauge"]["t"], reported["color"]) == (" ---- ", BAD_COLOR)  # padded as every ring centre


def test_ident_lights_from_xpdrident_and_sends_one_ident_per_press():
    head = Head()
    assert head.tiles()[IDENT]["gauge"]["p"] == 0
    head.press(IDENT)
    head.press(IDENT)
    assert head.sent == ["IDENT", "IDENT"]
    head.bus.set("XPDRIDENT", True)
    t = head.tiles()[IDENT]
    assert (t["label"], t["color"], t["gauge"]["p"]) == ("ON", GREEN, 100)


def test_the_reply_ring_follows_xpdrreply():
    head = Head()
    assert head.tiles()[REPORTED]["gauge"]["p"] == 0
    head.bus.set("XPDRREPLY", True)
    assert head.tiles()[REPORTED]["gauge"]["p"] == 100
    head.bus.set("XPDRREPLY", True, old=True)
    assert head.tiles()[REPORTED]["gauge"]["p"] == 0


# -- a malformed page is refused -----------------------------------------------


ENTRY = {"command": "XPDRCMD", "verb": "CODE", "report": "XPDRCODE"}


@pytest.mark.parametrize(
    "page",
    [
        {"keys": [{"id": 1, "label": "D", "text": "0", "press": {"digit": 0}}]},
        {"entry": ENTRY, "keys": [{"id": 1, "label": "D", "text": "8", "press": {"digit": 8}}]},
        {"keys": [{"id": 1, "label": "C", "text": "CLR", "press": {"entry": "back"}}]},
        {"entry": ENTRY, "keys": [{"id": 1, "label": "C", "show": "XPDRMODE", "entry": True}]},
        {"entry": dict(ENTRY, verb="code"), "keys": []},
        {"entry": dict(ENTRY, drop_on="VFR"), "keys": []},
        {"entry": {"command": "XPDRCMD"}, "keys": []},
        {"keys": [{"id": 1, "label": "C", "show": "X", "annunciate": {"from": "S", "warning": {1: ""}}}]},
        {"keys": [{"id": 1, "label": "C", "show": "X",
                   "annunciate": {"from": "S", "warning": {1: "A"}, "caution": {1: "B"}}}]},
        {"keys": [{"id": 1, "label": "C", "text": "X", "annunciate": {"from": "S"}}]},
        {"keys": [{"id": 1, "label": "C", "text": "X", "ring": "R"}]},
        {"keys": [{"id": 1, "text": "ALT", "words": ["ACTIVE"],
                   "press": {"command": "C", "verb": "A", "from": "K"}}]},
    ],
)
def test_a_malformed_entry_annunciate_ring_or_words_is_refused(page):
    with pytest.raises(PageError):
        Page(page)


# -- on the panel --------------------------------------------------------------


def _press(panel, key_id, hold=False):
    before = len(panel.feedback)
    panel.press(key_id, hold=hold)
    wait_until(lambda: len(panel.feedback) > before)
    return panel.feedback[-1][0]


def _settled(p, panel, test):
    return wait_until(lambda: panel.layout and test(panel) and p.thread.ack_due is None)


def _centre(panel, key_id):
    shown = [k for k in panel.layout if k["id"] == key_id]
    return shown[0].get("gauge", {}).get("t") if shown else None


def _open_xpdr(p, panel):
    """A press on the NAV view's code opens the XPDR view.  A press before
    the panel has drawn it would be dropped by the rebuild."""
    assert _press(panel, NAV_XPDR) == "ok"
    assert _settled(p, panel, lambda pn: _centre(pn, digit(0)) == "0")


def _xpdr_report(database, code=1200, mode=3):
    for key, value in (("XPDRCODE", code), ("XPDRMODE", mode), ("XPDRSPECIAL", 0),
                       ("XPDRREPLY", False), ("XPDRIDENT", False)):
        database.get_raw_item(key).set(value, old=False, bad=False, fail=False)


def test_on_the_panel_four_digits_write_one_command(rig, database):
    rec = Recorder()
    database.callback_add("test", "XPDRCMD", rec, None)
    _xpdr_report(database)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    _open_xpdr(p, panel)
    for d in (4, 5, 2):
        assert _press(panel, digit(d)) == "ok"
    assert _settled(p, panel, lambda pn: _centre(pn, CODE) == "452-")
    assert tile(panel, CODE)["color"] == EDIT_COLOR
    assert rec.calls == []
    assert _press(panel, digit(1)) == "ok"
    wait_until(lambda: rec.calls)
    assert [v.split(" ", 1)[1] for _k, v in rec.calls] == ["CODE 4521"]
    assert _settled(p, panel, lambda pn: tile(pn, CODE)["label"] == "CODE SENT")
    # The transponder reports it: the head shows the report.
    database.get_raw_item("XPDRCODE").set(4521, old=False, bad=False, fail=False)
    assert _settled(
        p, panel, lambda pn: (_centre(pn, CODE), tile(pn, CODE)["color"]) == ("4521", VALUE_COLOR)
    )


def test_on_the_panel_a_refused_code_shows_the_old_one_after_the_settle(
    rig, database, monkeypatch
):
    monkeypatch.setattr(page_module, "SETTLE_S", 0.5)
    _xpdr_report(database)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    _open_xpdr(p, panel)
    for d in (4, 5, 2, 1):
        _press(panel, digit(d))
    assert _settled(p, panel, lambda pn: tile(pn, CODE)["label"] == "CODE SENT")
    # Nothing changes on the bus: the thread's own clock brings the report back.
    assert _settled(p, panel, lambda pn: _centre(pn, CODE) == "1200")
    assert tile(panel, CODE)["color"] == VALUE_COLOR


def test_on_the_panel_the_digits_drop_after_the_wait(rig, database, monkeypatch):
    monkeypatch.setattr(page_module, "ENTRY_DROP_S", 0.5)
    _xpdr_report(database)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    _open_xpdr(p, panel)
    _press(panel, digit(4))
    assert _settled(p, panel, lambda pn: _centre(pn, CODE) == "4---")
    assert _settled(p, panel, lambda pn: _centre(pn, CODE) == "1200")


def test_on_the_panel_a_long_press_on_clr_clears(rig, database):
    rec = Recorder()
    database.callback_add("test", "XPDRCMD", rec, None)
    _xpdr_report(database)
    p, panel = rig(page=PAGE)
    assert accepted(p, panel)
    _open_xpdr(p, panel)
    _press(panel, digit(4))
    _press(panel, digit(5))
    assert _press(panel, CLR) == "ok"
    assert _settled(p, panel, lambda pn: _centre(pn, CODE) == "4---")
    assert tile(panel, CLR).get("hold") is True  # so the firmware reports it
    assert _press(panel, CLR, hold=True) == "ok"
    assert _settled(p, panel, lambda pn: _centre(pn, CODE) == "1200")
    assert _press(panel, CLR) == "alert"  # nothing left to take off
    assert _press(panel, IDENT, hold=True) == "alert"
    assert rec.calls == []


def test_on_the_panel_a_rail_tap_drops_the_digits(rig, database):
    _xpdr_report(database)
    p, panel = rig(pages=[("src/fixgw/config/tessera/page.yaml", None), (PAGE, "lc:e09b")])
    assert accepted(p, panel)
    wait_until(lambda: p.thread.rail_ok)
    panel.tap_rail(1)
    assert _settled(p, panel, lambda pn: _centre(pn, NAV_XPDR) == "1200")
    _open_xpdr(p, panel)
    _press(panel, digit(4))
    assert _settled(p, panel, lambda pn: _centre(pn, CODE) == "4---")
    panel.tap_rail(1)  # back to the NAV view
    assert _settled(p, panel, lambda pn: _centre(pn, NAV_XPDR) == "1200")
    _open_xpdr(p, panel)
    assert _settled(p, panel, lambda pn: _centre(pn, CODE) == "1200")
