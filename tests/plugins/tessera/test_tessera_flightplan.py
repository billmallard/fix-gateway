"""The Tessera flight plan page against the scripted panel (TESS7, AER-7035).

Launcher keys only (Bill's ruling on AER-7051, 2026-12-01): each key pulses a
pyEfis touchscreen button whose stock binding shows the FLIGHTPLAN screen and
opens a page of the flight plan instrument (pyEfis #692).  The head writes no
FPLCMD.  The plugin runs on its own thread with the real database and real
pyserial, talking to panel.py over a pty.
"""

import pytest

from fixgw.plugins.tessera.page import Page

from tests.waiting import wait_until

from .test_tessera import accepted, rig, fast, tile  # noqa: F401

SHIPPED_FPL = "src/fixgw/config/tessera/flightplan.yaml"

# The shipped page, key by key: (key id, label, the pyEfis button pulsed, the
# `flightplan page` argument its stock binding opens).  Pinned by hand, so a
# reshuffle of the page file or of pyEfis's slots shows up here.
LAUNCHERS = [
    (1, "FLIGHT PLAN", "TSBTN144", "fpl"),
    (2, "DIRECT TO", "TSBTN145", "dto"),
    (3, "PROCEDURES", "TSBTN146", "proc"),
    (4, "CATALOG", "TSBTN147", "catalog"),
    (5, "ADD WAYPOINT", "TSBTN148", "entry"),
    (6, "FPL MENU", "TSBTN149", "menu"),
]


class Ordered:
    """Every callback on the keys it is added to, in order, across keys."""

    def __init__(self, database, keys):
        self.calls = []
        for key in keys:
            database.callback_add("test", key, self, None)

    def __call__(self, key, value, udata):
        self.calls.append((key, value[0]))


@pytest.mark.parametrize("key_id, label, button, _page", LAUNCHERS)
def test_each_launcher_key_pulses_its_pyefis_button(
    rig, database, key_id, label, button, _page
):
    buttons = [b for _i, _l, b, _p in LAUNCHERS]
    rec = Ordered(database, buttons + ["FPLCMD", "FPLSEQ"])
    p, panel = rig(page=SHIPPED_FPL)
    assert accepted(p, panel)
    assert tile(panel, key_id)["label"] == label
    assert panel.press(key_id)
    wait_until(lambda: ("ok", key_id) in panel.feedback)
    # True then False, as a button would; no other launcher, and no command.
    assert rec.calls == [(button, True), (button, False)]


def test_the_page_writes_only_its_buttons():
    """The head reaches the flight plan work and pyEfis does it: no FPLCMD,
    no flight plan key at all, only the six buttons and the system menu."""
    page = Page.load(SHIPPED_FPL)
    assert page.written_keys() == sorted(
        [b for _i, _l, b, _p in LAUNCHERS] + ["SYSMENU"]
    )
    assert page.shown_keys() == []


def test_shipped_page_has_exactly_the_keys_we_specify(database):
    page = Page.load(SHIPPED_FPL)
    assert page.name == "FPL"
    launchers = [k for k in page.keys if k.press and k.press[1] != "SYSMENU"]
    assert [(k.id, k.label, k.press) for k in launchers] == [
        (i, label, ("pulse", button, None)) for i, label, button, _p in LAUNCHERS
    ]
    # Opening the page on the rail leaves pyEfis's screen alone.
    assert page.focus is None
    for _i, _l, button, _p in LAUNCHERS:
        assert database.get_raw_item(button).typestring == "bool"
