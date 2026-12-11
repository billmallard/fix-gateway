"""The Tessera autopilot page against the scripted panel (TESS5, AER-7033).

The AFC umbrella's rules on the hand-held head (doc/plugins/tessera.md,
"The autopilot page"): a press is a request (APCMD, then APCMDSEQ), a key
lights only from the state the source reports, APCAPS greys, stale state is
NO DATA, and no key sends DISC.  The plugin runs on its own thread with the
real database and real pyserial, talking to panel.py over a pty.
"""

import os
import time

import pytest
import yaml

import fixgw.plugins.tessera as tessera
from fixgw.autopilot_names import LATERAL_MODES, REQUESTS, VERTICAL_MODES
from fixgw.autopilot import MSG_HOLD_S
from fixgw.plugins.tessera import autopilot, protocol
from fixgw.plugins.tessera.page import LVL_OFF_COLOR, MODE_LOOKS, Page, PageError
from tests.waiting import wait_until

from .test_tessera import (  # noqa: F401
    SHIPPED_CONNECTION,
    SHIPPED_PAGE,
    accepted,
    fast,
    rig,
    tile,
)

SHIPPED_AP = "src/fixgw/config/tessera/autopilot.yaml"
DATABASE_AP = "src/fixgw/config/database/autopilot.yaml"

# The shipped page, key by key: the request each mode key sends.  This is the
# button-to-request half of the done-when, pinned by hand so a reshuffle of
# the page file shows up here.
MODE_KEYS = {
    5: "AP",
    6: "FD",
    7: "HDG",
    8: "ALT",
    9: "VS",
    10: "IAS",
    11: "YD",
    12: "LVL",
    13: "NAV",
    14: "APR",
}
# The target keys: (key id, the value shown, the pyEfis focus button pulsed).
TARGET_KEYS = [
    (1, "HEADBUG", "TSBTN132"),
    (2, "ALTSEL", "TSBTN141"),
    (3, "VSSEL", "TSBTN142"),
    (4, "IASSEL", "TSBTN143"),
]
ALL_CAPS = ",".join(r for r in REQUESTS if r != "DISC")
QUIET = {
    "APENG": False,
    "FDENG": False,
    "YDENG": False,
    "APLAT": "",
    "APLATARM": "",
    "APVERT": "",
    "APVERTARM": "",
    "APALTCAP": False,
    "APCAPS": ALL_CAPS,
    "APMSG": "",
}


class Ordered:
    """Every callback on the keys it is added to, in order, across keys."""

    def __init__(self, database, keys):
        self.calls = []
        for key in keys:
            database.callback_add("test", key, self, None)

    def __call__(self, key, value, udata):
        self.calls.append((key, value[0]))


def source(database, **state):
    """The autopilot source's write of every state and health key: what
    AFC2 does at least once per tol.  Unnamed keys take QUIET's value."""
    for key, value in dict(QUIET, **state).items():
        database.write(key, value)


def ap_rig(rig, database, **state):
    source(database, **state)
    p, panel = rig(page=SHIPPED_AP)
    assert accepted(p, panel)
    return p, panel


def looks(panel):
    """{mode: label} for every mode key the panel shows."""
    return {mode: tile(panel, key_id)["label"] for key_id, mode in MODE_KEYS.items()}


def lit(panel):
    return {m: s for m, s in looks(panel).items() if s in ("ACTIVE", "ARMED")}


# -- presses are requests ------------------------------------------------------


def test_each_mode_key_writes_its_request_then_bumps_the_counter(rig, database):
    """The button-to-request map: APCMD first, APCMDSEQ last and one up,
    so the source acts on the counter with the command in place."""
    rec = Ordered(database, ["APCMD", "APCMDSEQ"])
    p, panel = ap_rig(rig, database)
    for n, (key_id, mode) in enumerate(MODE_KEYS.items(), start=1):
        assert panel.press(key_id)
        wait_until(lambda: ("ok", key_id) in panel.feedback)
        assert rec.calls[-2:] == [("APCMD", mode), ("APCMDSEQ", n)]
    assert len(rec.calls) == 2 * len(MODE_KEYS)


def test_two_presses_of_one_key_are_two_requests(rig, database):
    rec = Ordered(database, ["APCMDSEQ"])
    p, panel = ap_rig(rig, database)
    database.write("APCMDSEQ", 41)  # another head's earlier requests
    rec.calls.clear()
    panel.press(7)
    wait_until(lambda: len(rec.calls) == 1)
    panel.press(7)
    wait_until(lambda: len(rec.calls) == 2)
    assert rec.calls == [("APCMDSEQ", 42), ("APCMDSEQ", 43)]


def test_the_counter_wraps_to_zero_past_its_max():
    def read(key):
        return (autopilot.SEQ_MAX, False, False, False, False, False)

    assert autopilot.request_writes("HDG", read) == [("APCMD", "HDG"), ("APCMDSEQ", 0)]


def test_seq_max_is_the_database_max():
    with open(DATABASE_AP) as f:
        items = {i["key"]: i for i in yaml.safe_load(f)["items"]}
    assert items["APCMDSEQ"]["max"] == autopilot.SEQ_MAX


def test_a_press_lights_nothing(rig, database):
    """The head asks, the autopilot decides: with no answer from the source,
    the pressed key stays as the source last reported it."""
    p, panel = ap_rig(rig, database)
    pushes = p.thread.counters["pushes"]
    panel.press(7)
    wait_until(lambda: ("ok", 7) in panel.feedback)
    # The press wrote APCMD and APCMDSEQ, which no key shows: nothing is
    # pushed, and HDG is still off.  (Three refresh periods for a push that
    # should not come.)
    time.sleep(3 * p.thread.min_refresh)  # Behaviour under test: no push may come.
    assert p.thread.counters["pushes"] == pushes
    assert tile(panel, 7)["label"] == "OFF"
    # The source enters HDG: now it lights.
    database.write("APLAT", "HDG")
    wait_until(lambda: tile(panel, 7)["label"] == "ACTIVE")


def test_the_page_writes_no_state_key(database):
    """Only the source writes state: the page writes the two request keys
    and the focus and menu buttons, nothing else."""
    page = Page.load(SHIPPED_AP)
    assert page.written_keys() == sorted(
        ["APCMD", "APCMDSEQ", "SYSMENU"] + [btn for _i, _k, btn in TARGET_KEYS]
    )
    assert not set(page.written_keys()) & set(autopilot.STATE_KEYS)


def test_no_key_sends_disc():
    """The direct disconnect is not a panel key (brief 5.7)."""
    assert "DISC" not in autopilot.MODES
    with pytest.raises(PageError, match="disconnect"):
        Page({"keys": [{"id": 1, "mode": "DISC"}]})


# -- lamps follow the source ---------------------------------------------------

# (the source's state, the keys lit and how).  The lamp-to-reported-key half
# of the done-when: each row names the key that lights the lamp.  Worked
# examples through the plugin; the rule itself is the table in
# fixgw/autopilot_names.py (BRF45), which pyEfis's head is checked against.
LAMPS = [
    ({}, {}),
    ({"APENG": True}, {"AP": "ACTIVE"}),
    ({"FDENG": True}, {"FD": "ACTIVE"}),
    ({"YDENG": True}, {"YD": "ACTIVE"}),
    ({"APLAT": "HDG"}, {"HDG": "ACTIVE"}),
    ({"APLAT": "GPS"}, {"NAV": "ACTIVE"}),
    ({"APLAT": "VOR"}, {"NAV": "ACTIVE"}),
    ({"APLAT": "LOC"}, {"NAV": "ACTIVE"}),
    ({"APLAT": "BC"}, {"NAV": "ACTIVE"}),
    ({"APLAT": "HDG", "APLATARM": "GPS"}, {"HDG": "ACTIVE", "NAV": "ARMED"}),
    ({"APLAT": "ROL"}, {}),
    ({"APLAT": "LVL", "APVERT": "LVL"}, {"LVL": "ACTIVE"}),
    ({"APVERT": "ALT"}, {"ALT": "ACTIVE"}),
    ({"APVERT": "VS", "APVERTARM": "ALT"}, {"VS": "ACTIVE", "ALT": "ARMED"}),
    ({"APVERT": "VS", "APALTCAP": True}, {"VS": "ACTIVE", "ALT": "ARMED"}),
    ({"APVERT": "IAS"}, {"IAS": "ACTIVE"}),
    ({"APVERT": "PIT"}, {}),
    ({"APVERT": "ALT", "APVERTARM": "GS"}, {"ALT": "ACTIVE", "APR": "ARMED"}),
    ({"APLAT": "LOC", "APVERT": "GS"}, {"NAV": "ACTIVE", "APR": "ACTIVE"}),
    ({"APLAT": "GPS", "APVERT": "GP"}, {"NAV": "ACTIVE", "APR": "ACTIVE"}),
    ({"APLAT": "hdg"}, {"HDG": "ACTIVE"}),
]


def test_each_lamp_follows_its_reported_key(rig, database):
    """Every row of LAMPS through the real plugin, in place on one grid.
    (One plugin for the table: the database fixture costs a second a test.)"""
    p, panel = ap_rig(rig, database)
    # A state no row shows, set between rows: two rows with the same lamps
    # would otherwise pass on the frame before the second row's push.
    marker = {"AP": "ACTIVE", "FD": "ACTIVE", "YD": "ACTIVE"}
    for state, want in LAMPS:
        assert want != marker
        source(database, APENG=True, FDENG=True, YDENG=True)
        wait_until(lambda: lit(panel) == marker)
        source(database, **state)
        wait_until(
            lambda: lit(panel) == want,
            message="row {} to light {}".format(state, want),
        )
    # Lamps change label, colour and ring only: the grid was built once, so a
    # press waiting for its feedback is never dropped by a lamp.
    assert panel.rebuilds == 1


def test_the_look_of_each_state(rig, database):
    p, panel = ap_rig(rig, database, APLAT="HDG", APLATARM="GPS", APCAPS="AP,HDG,NAV,LVL")
    shown = {m: tile(panel, i) for i, m in MODE_KEYS.items()}
    assert shown["HDG"]["color"] == MODE_LOOKS["active"][1] == "#00FF00"
    assert shown["HDG"]["gauge"] == {"p": 100, "t": "HDG"}
    assert shown["NAV"]["label"] == "ARMED" and shown["NAV"]["gauge"]["p"] == 100
    assert shown["AP"]["label"] == "OFF" and shown["AP"]["gauge"]["p"] == 0
    assert shown["LVL"]["label"] == "OFF" and shown["LVL"]["color"] == LVL_OFF_COLOR
    assert shown["YD"]["label"] == "UNAVAILABLE"


def test_apcaps_greys_what_the_source_cannot_fly_and_a_press_still_asks(
    rig, database
):
    rec = Ordered(database, ["APCMD"])
    p, panel = ap_rig(rig, database, APCAPS="AP,FD,HDG,NAV,ALT,VS,LVL")
    assert {m for m, s in looks(panel).items() if s == "UNAVAILABLE"} == {
        "YD",
        "IAS",
        "APR",
    }
    # Greyed is a look: the source refuses what it cannot fly, and says why.
    panel.press(11)
    wait_until(lambda: ("APCMD", "YD") in rec.calls)
    # A lit key stays lit whatever APCAPS says: the source is flying it.
    database.write("APVERT", "IAS")
    wait_until(lambda: tile(panel, 10)["label"] == "ACTIVE")


def test_stale_state_is_removed_not_frozen(rig, database):
    """One old, bad or failed state or health key: every mode key reads NO
    DATA, none lit.  Fresh again: the source's state comes back."""
    p, panel = ap_rig(rig, database, APENG=True, APLAT="HDG", APVERT="ALT")
    assert lit(panel) == {"AP": "ACTIVE", "HDG": "ACTIVE", "ALT": "ACTIVE"}
    for key in autopilot.STATE_KEYS:
        for flag in ("old", "bad", "fail"):
            setattr(database.get_raw_item(key), flag, True)
            wait_until(
                lambda: set(looks(panel).values()) == {"NO DATA"},
                message="every mode key to read NO DATA with {} {}".format(key, flag),
            )
            assert all(tile(panel, i)["gauge"]["p"] == 0 for i in MODE_KEYS)
            setattr(database.get_raw_item(key), flag, False)
            # The source's next write: the reading is whole again.
            source(database, APENG=True, APLAT="HDG", APVERT="ALT")
            wait_until(
                lambda: lit(panel)
                == {"AP": "ACTIVE", "HDG": "ACTIVE", "ALT": "ACTIVE"},
                message="AP, HDG and ALT to light again after {} {}".format(key, flag),
            )


def test_a_source_that_goes_quiet_is_removed_by_its_tol(rig, database):
    """The database's own expiry, not a writer's flag: the path a dead
    source takes."""
    p, panel = ap_rig(rig, database, APENG=True)
    assert tile(panel, 5)["label"] == "ACTIVE"
    database.get_raw_item("APLATARM").expire()
    wait_until(lambda: tile(panel, 5)["label"] == "NO DATA")


def test_lvl_is_one_press(rig, database):
    """No confirm hold, no focus, whatever the panel shows."""
    page = Page.load(SHIPPED_AP)
    lvl = next(k for k in page.keys if k.mode == "LVL")
    assert not lvl.confirm
    rec = Ordered(database, ["APCMD"])
    p, panel = ap_rig(rig, database)
    database.get_raw_item("APLAT").old = True  # even with no autopilot data
    panel.press(12)
    wait_until(lambda: rec.calls == [("APCMD", "LVL")])
    assert "cf" not in tile(panel, 12)


# Reported modes that light no key: the autopilot holding the attitude it was
# given, with no mode selected.  pyEfis's head declares the same.
NO_KEY_LATERAL = ("ROL",)
NO_KEY_VERTICAL = ("PIT",)


def test_every_reported_mode_lights_a_key_or_is_declared_keyless():
    """A name added to fixgw/autopilot_names.py must light a key here, or be
    declared as lighting none, as pyEfis's test_mode_enums holds the display."""
    quiet = dict(QUIET)

    def reading(**state):
        values = dict(quiet, **state)
        return autopilot.Reading(lambda k: (values[k], False, False, False, False))

    for axis, active, armed, keyless in (
        (LATERAL_MODES, "APLAT", "APLATARM", NO_KEY_LATERAL),
        (VERTICAL_MODES, "APVERT", "APVERTARM", NO_KEY_VERTICAL),
    ):
        for name in axis:
            lights = [m for m in autopilot.MODES if autopilot.lamp(m, reading(**{active: name})) == "active"]
            if name in keyless:
                assert lights == [], name
            else:
                assert lights, name
                if name != "LVL":  # LVL is never an armed mode
                    assert [
                        m
                        for m in autopilot.MODES
                        if autopilot.lamp(m, reading(**{armed: name})) == "armed"
                    ] == lights, name


# -- the targets ---------------------------------------------------------------


@pytest.mark.parametrize("key_id, shown, focus", TARGET_KEYS)
def test_a_tap_on_a_target_gives_pyefis_knob_to_it(rig, database, key_id, shown, focus):
    rec = Ordered(database, [focus])
    p, panel = ap_rig(rig, database)
    panel.press(key_id)
    wait_until(lambda: ("ok", key_id) in panel.feedback)
    assert rec.calls == [(focus, True), (focus, False)]


def test_the_targets_show_the_bus_values(rig, database):
    p, panel = ap_rig(rig, database)
    for key, value in (("HEADBUG", 95.0), ("ALTSEL", 8500), ("VSSEL", -700), ("IASSEL", 105.0)):
        database.write(key, value)
    want = {1: "095", 2: "8500", 3: "-700", 4: "105"}
    wait_until(lambda: {i: tile(panel, i)["gauge"]["t"] for i in want} == want)


def test_focus_buttons_are_bool_keys_in_the_database(database):
    for _i, _k, focus in TARGET_KEYS:
        assert database.get_raw_item(focus).typestring == "bool"


# -- the page file -------------------------------------------------------------


def test_shipped_page_has_exactly_the_buttons_we_specify(database):
    page = Page.load(SHIPPED_AP)
    assert page.name == "AUTOPILOT"
    assert {k.id: k.mode for k in page.keys if k.mode} == MODE_KEYS
    assert [(k.id, k.show, k.press[1]) for k in page.keys if k.show] == TARGET_KEYS
    # pyEfis's knob goes to the heading bug as the rail opens the page.
    assert page.focus == "TSBTN132"
    # Every key shown, the state keys of every mode key included, is in the
    # database, so the page redraws on each.
    assert set(autopilot.STATE_KEYS) <= set(page.shown_keys())
    for key in page.named_keys():
        database.get_raw_item(key)


def test_shipped_connection_puts_the_page_on_the_rail(database):
    with open(SHIPPED_CONNECTION) as f:
        cfg = yaml.safe_load(f)["tessera"]
    cfg = dict(cfg, CONFIGPATH=os.path.abspath("src/fixgw/config"))
    cfg.pop("load"), cfg.pop("module")
    p = tessera.Plugin("tessera", cfg, {})
    assert p.pages[2].name == "AUTOPILOT"
    assert p.icons[2] == "lc:e1de"  # Lucide "plane"


@pytest.mark.parametrize(
    "key",
    [
        {"id": 1, "mode": "HDG", "label": "X"},
        {"id": 1, "mode": "HDG", "show": "BARO"},
        {"id": 1, "mode": "HDG", "press": {"pulse": "TSBTN11"}},
        {"id": 1, "mode": "HDG", "confirm": True},
        {"id": 1, "mode": "HEADING"},
        {"id": 1, "mode": "hdg"},
    ],
    ids=["label", "show", "press", "confirm", "unknown", "lower-case"],
)
def test_a_mode_key_takes_nothing_but_its_mode(key):
    with pytest.raises(PageError):
        Page({"keys": [key]})


# -- the source's message in the banner (AER-7033) ------------------------------

REFUSAL = "NAV refused: no signal on NAV1"


def notices_settle(panel, n):
    """True once the panel has shown n banners and no more come.  Raises
    AssertionError if fewer than n ever come."""
    wait_until(
        lambda: len(panel.notices) >= n,
        message="the panel to show {} banner(s)".format(n),
    )
    time.sleep(0.3)  # Behaviour under test: no further banner may come.
    return len(panel.notices) == n


def test_a_refusal_shows_in_the_banner(rig, database):
    """A refused press changes no lamp; the source's reason is the only sign,
    so it goes in the panel's warning banner for as long as APMSG holds it."""
    p, panel = rig(page=SHIPPED_AP, notify=True)
    source(database)
    assert accepted(p, panel)
    source(database, APMSG=REFUSAL)
    assert notices_settle(panel, 1)
    assert panel.notices == [("warn", int(MSG_HOLD_S), REFUSAL)]
    assert p.thread.counters["notices"] == 1


def test_a_message_shows_once_however_often_the_source_rewrites_it(rig, database):
    p, panel = rig(page=SHIPPED_AP, notify=True)
    source(database, APMSG=REFUSAL)
    assert notices_settle(panel, 1)
    for _ in range(3):  # AFC2 rewrites every key at least once per tol
        source(database, APMSG=REFUSAL)
    assert notices_settle(panel, 1)
    source(database, APMSG="")  # the hold ran out
    wait_until(lambda: p.thread.noticed == "")
    source(database, APMSG=REFUSAL)  # the same refusal, a new press
    assert notices_settle(panel, 2)


def test_a_stale_message_is_not_shown(rig, database):
    """Stale is removed, not shown: an old APMSG is from a source that has
    gone quiet."""
    source(database, APMSG=REFUSAL)
    database.get_raw_item("APMSG").old = True
    p, panel = rig(page=SHIPPED_AP, notify=True)
    assert accepted(p, panel)
    time.sleep(0.3)  # Behaviour under test: the stale message must not be shown.
    assert panel.notices == []


def test_the_banner_waits_for_the_autopilot_page(rig, database):
    """A page with no mode keys shows no autopilot message; one still held
    when the pilot opens the autopilot page shows then."""
    source(database)
    p, panel = rig(pages=[(SHIPPED_PAGE, None), (SHIPPED_AP, "lc:e1de")], notify=True)
    assert accepted(p, panel)
    source(database, APMSG=REFUSAL)
    time.sleep(0.3)  # Behaviour under test: no banner off the autopilot page.
    assert panel.notices == []
    wait_until(lambda: p.thread.rail_ok)
    assert panel.tap_rail(1)
    assert notices_settle(panel, 1)


def test_a_panel_without_banners_gets_no_notify_line(rig, database):
    """Firmware before the banner (no "notify":1, as 0.9.0) would answer
    INVALID; nothing is sent."""
    p, panel = rig(page=SHIPPED_AP)
    source(database, APMSG=REFUSAL)
    assert accepted(p, panel)
    time.sleep(0.3)  # Behaviour under test: no AD_NOTIFY line may be sent.
    assert panel.lines("AD_NOTIFY") == []


@pytest.mark.parametrize(
    "level, seconds, text, line",
    [
        ("warn", 10.0, REFUSAL, "AD_NOTIFY warn 10 " + REFUSAL),
        ("warn", 0, "x", "AD_NOTIFY warn 1 x"),
        ("warn", 99, "x", "AD_NOTIFY warn 30 x"),
        ("warn", 5, "two\nlines", "AD_NOTIFY warn 5 two lines"),
        ("warn", 5, "y" * 150, "AD_NOTIFY warn 5 " + "y" * 100),
    ],
    ids=["refusal", "floor", "ceiling", "one-line", "length"],
)
def test_notify_line_is_one_line_the_firmware_parses(level, seconds, text, line):
    assert protocol.notify_line(level, seconds, text) == line
