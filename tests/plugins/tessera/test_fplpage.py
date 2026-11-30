"""The Tessera flight plan page (TESS7, AER-7035) against the scripted panel.

Commands go to the real flight plan engine (fixgw.plugins.flightplan), which
answers FPLCMD inside the write as the gateway does; a test with no engine
checks the press that nothing answers.  The route is committed in the
editor's order (every slot, the segment table, FPLCOUNT, then FPLSEQ), as
tests/plugins/flightplan/test_plugin.py commits it.
"""

import os
import time

import pytest
import yaml

import fixgw.plugins.flightplan as flightplan
import fixgw.plugins.flightplan.engine as engine
import fixgw.plugins.tessera as tessera
from fixgw.plugins.tessera import fplpage
from fixgw.plugins.tessera.fplpage import FplPage
from fixgw.plugins.tessera.page import PageError

from ..flightplan.test_plugin import make_config, write_route
from .test_tessera import (  # noqa: F401 (fixtures)
    SHIPPED_CONNECTION,
    SHIPPED_PAGE,
    Recorder,
    accepted,
    fast,
    rig,
    tile,
    wait_for,
)

SHIPPED_FPL = "src/fixgw/config/tessera/flightplan.yaml"
ROUTE_ICON = "lc:e53e"  # Lucide "route"
FPL_FIRST = [(SHIPPED_FPL, None)]
KNOB = "ENC3"

# North along the prime meridian: three en route fixes, then an approach
# segment of IAF, FAF and MAP.
ROUTE = [
    ("KAAA", 0.0, 0, ""),
    ("ALPHA", 0.5, 0, ""),
    ("BRAVO", 1.0, 0, ""),
    ("CHARL", 1.5, 0x02, "IAF"),
    ("DELTA", 2.0, 0x04, "FAF"),
    ("ECHO", 2.5, 0x08, "MAP"),
]


def route(hold_at=None):
    wps, segs = [], []
    for n, (ident, lat, flags, _role) in enumerate(ROUTE, start=1):
        wp = engine.Waypoint(ident, lat, 0.0, type=engine.TYPE_FIX, flags=flags, sgi=n)
        if n == hold_at:
            wp.pt, wp.crs, wp.dst, wp.turn = "HM", 0.0, 4.0, "R"
        wps.append(wp)
    for n in range(1, 4):
        ident = ROUTE[n - 1][0]
        segs.append(engine.Segment(engine.SEGKIND_WAYPOINT, "", ident, ident, n, n))
    segs.append(engine.Segment(4, "RNAV1.CHARL", "CHARL", "ECHO", 4, 6))
    for wp in wps[3:]:
        wp.sgi = 4
    return wps, segs


@pytest.fixture
def engine_on(database, tmp_path):
    """The real flight plan engine, a route loaded and a good position just
    south of the first fix.  Returns the plugin; its update cycle runs only
    when a test calls it."""

    def make(hold_at=None, seq=1):
        pl = flightplan.Plugin("flightplan", make_config(tmp_path), {})
        database.write("GPS_FIX_TYPE", 3)
        database.write("LAT", -0.1)
        database.write("LONG", 0.0)
        database.write("GS", 120.0)
        database.write("TRACK", 0.0)
        database.write("MAGVAR", 0.0)
        wps, segs = route(hold_at)
        write_route(database, wps, name="TEST", seq=seq, segments=segs)
        assert database.read("FPLLDSEQ")[0] == seq
        pl.thread._run_update_cycle()
        return pl

    return make


def press_and_answer(panel, key_id):
    n = len(panel.feedback)
    assert panel.press(key_id)
    assert wait_for(lambda: len(panel.feedback) > n)
    return panel.feedback[n]


def slots(panel):
    return [(tile(panel, i)["gauge"]["t"], tile(panel, i)["label"]) for i in range(1, 7)]


# -- what the page shows ---------------------------------------------------------


def test_the_page_shows_the_plan_with_the_to_waypoint_highlighted(rig, engine_on, database):
    engine_on()
    database.write("FPLCMD", "1 ACT 2")
    assert database.read("FPLCMDACK")[0] == 1
    p, panel = rig(pages=FPL_FIRST)
    assert accepted(p, panel)
    assert wait_for(lambda: tile(panel, 2)["label"] == "> 2 TO")
    assert slots(panel) == [
        ("KAAA", "1"),
        ("ALPHA", "> 2 TO"),
        ("BRAVO", "3"),
        ("CHARL", "4 IAF"),
        ("DELTA", "5 FAF"),
        ("ECHO", "6 MAP"),
    ]
    assert tile(panel, 2)["color"] == fplpage.HIGHLIGHT_COLOR
    assert tile(panel, 1)["color"] == fplpage.PASSED_COLOR
    # Every key but the gear is a gauge tile, so a refresh is in place.
    assert all("gauge" in k for k in panel.layout if k["id"] != 18)
    assert len(panel.layout) == 18
    assert tile(panel, fplpage.APR_ID)["color"] == fplpage.VALUE_COLOR


def test_no_plan_says_so_and_greys_the_slot_commands(rig, database):
    p, panel = rig(pages=FPL_FIRST)
    assert accepted(p, panel)
    assert tile(panel, 1)["gauge"]["t"] == "NO PLAN"
    for key_id in (fplpage.DIRECT_ID, fplpage.ACT_ID, fplpage.APR_ID, fplpage.HOLD_ID):
        assert tile(panel, key_id)["color"] == fplpage.DISABLED_COLOR


def test_values_follow_the_engine_in_place(rig, engine_on, database):
    pl = engine_on()
    database.write("FPLCMD", "1 ACT 2")
    pl.thread._run_update_cycle()
    p, panel = rig(pages=FPL_FIRST)
    assert accepted(p, panel)
    assert wait_for(lambda: tile(panel, fplpage.TO_ID)["gauge"]["t"] == "ALPHA")
    assert tile(panel, fplpage.FROM_ID)["gauge"]["t"] == "KAAA"
    assert tile(panel, fplpage.NEXT_ID)["gauge"]["t"] == "BRAVO"
    phase = database.read("FPLPHASE")[0]
    assert tile(panel, fplpage.TO_ID)["label"] == ("TO " + phase).strip()
    dis = database.read("WPDIS")[0]
    assert tile(panel, fplpage.DIS_ID)["gauge"]["t"] == "{:.1f}".format(dis)
    database.write("WPETE", 3725)
    assert wait_for(lambda: tile(panel, fplpage.ETE_ID)["gauge"]["t"] == "1:02")
    database.write("WPETE", 125)
    assert wait_for(lambda: tile(panel, fplpage.ETE_ID)["gauge"]["t"] == "2:05")
    assert panel.rebuilds == 1  # the first layout only


# -- the knob ---------------------------------------------------------------------


def test_the_knob_moves_the_highlight_and_the_window(rig, engine_on, database):
    engine_on()
    database.write("FPLCMD", "1 ACT 2")
    p, panel = rig(pages=FPL_FIRST)
    assert accepted(p, panel)
    database.write(KNOB, 2)
    assert wait_for(lambda: tile(panel, 4)["label"] == "> 4 IAF")
    assert tile(panel, 4)["color"] == fplpage.HIGHLIGHT_COLOR
    assert tile(panel, 2)["color"] == fplpage.ACTIVE_COLOR
    assert tile(panel, fplpage.DIRECT_ID)["label"] == "TO CHARL"
    assert tile(panel, fplpage.ACT_ID)["label"] == "LEG CHARL"
    # It stops at the end of the plan rather than wrapping.
    database.write(KNOB, 10)
    assert wait_for(lambda: tile(panel, 6)["label"] == "> 6 MAP")
    database.write(KNOB, -10)
    assert wait_for(lambda: tile(panel, 1)["label"] == "> 1")
    assert panel.rebuilds == 1
    assert p.thread.counters["knob_steps"] == 22


def test_a_long_plan_scrolls_the_window(rig, database):
    """Twelve slots, no engine: the window keeps the highlight in view."""
    for n in range(1, 13):
        database.write("FPL%dID" % n, "WP%d" % n)
    database.write("FPLCOUNT", 12)
    database.write("FPLLDSEQ", 5)
    database.write("FPLSEQ", 5)
    p, panel = rig(pages=FPL_FIRST)
    assert accepted(p, panel)
    assert [t for t, _l in slots(panel)] == ["WP%d" % n for n in range(1, 7)]
    database.write(KNOB, 8)  # 1 -> 9: the window stops at the plan's end
    assert wait_for(lambda: tile(panel, 3)["label"] == "> 9")
    assert [t for t, _l in slots(panel)] == ["WP%d" % n for n in range(7, 13)]
    database.write(KNOB, -6)  # 9 -> 3: one slot before it stays in view
    assert wait_for(lambda: tile(panel, 2)["label"] == "> 3")
    assert [t for t, _l in slots(panel)] == ["WP%d" % n for n in range(2, 8)]


def test_the_knob_moves_nothing_while_another_page_shows(rig, engine_on, database):
    engine_on()
    p, panel = rig(pages=[(SHIPPED_PAGE, None), (SHIPPED_FPL, ROUTE_ICON)])
    assert accepted(p, panel)
    database.write(KNOB, 3)
    time.sleep(0.3)
    page = p.pages[1]
    assert page.highlight in (None, 1)
    assert panel.tap_rail(1)
    assert wait_for(lambda: panel.context.get("page") == "FPL")
    assert wait_for(lambda: tile(panel, 1)["label"].startswith("> 1"))


def test_opening_the_page_releases_pyefis_knob(rig, database):
    """The rail tap pulses focus, TSBTN140: pyEfis lets go of the knob, so a
    turn moves the highlight and no value on the glass."""
    rec = Recorder()
    database.callback_add("test", "TSBTN140", rec, None)
    p, panel = rig(pages=[(SHIPPED_PAGE, None), (SHIPPED_FPL, ROUTE_ICON)])
    assert accepted(p, panel) and wait_for(lambda: p.thread.rail_ok)
    assert panel.tap_rail(1)
    assert wait_for(lambda: rec.calls == [("TSBTN140", True), ("TSBTN140", False)])


# -- commands and their answers ----------------------------------------------------


def test_direct_to_the_highlighted_waypoint(rig, engine_on, database):
    engine_on()
    p, panel = rig(pages=FPL_FIRST)
    assert accepted(p, panel)
    database.write(KNOB, 2)  # 1 -> 3
    assert wait_for(lambda: tile(panel, 3)["label"] == "> 3")
    assert press_and_answer(panel, fplpage.DIRECT_ID) == ("ok", fplpage.DIRECT_ID)
    seq = abs(database.read("FPLCMDACK")[0])
    assert database.read("FPLCMD")[0] == "%d DTO 3" % seq
    assert database.read("FPLSTATE")[0] == engine.STATE_DIRECT
    assert database.read("FPLACTLEG")[0] == 3
    assert wait_for(lambda: tile(panel, fplpage.STATUS_ID)["gauge"]["t"] == "DONE")
    assert tile(panel, fplpage.STATUS_ID)["color"] == fplpage.DONE_COLOR


def test_activate_the_highlighted_leg(rig, engine_on, database):
    engine_on()
    p, panel = rig(pages=FPL_FIRST)
    assert accepted(p, panel)
    database.write(KNOB, 1)
    assert wait_for(lambda: tile(panel, 2)["label"] == "> 2")
    assert press_and_answer(panel, fplpage.ACT_ID) == ("ok", fplpage.ACT_ID)
    assert database.read("FPLCMD")[0].split()[1:] == ["ACT", "2"]
    assert database.read("FPLSTATE")[0] == engine.STATE_LEG
    assert database.read("FPLACTLEG")[0] == 2
    # The highlight follows the TO waypoint again after a command.
    assert wait_for(lambda: tile(panel, 2)["label"] == "> 2 TO")


def test_activate_approach_flies_direct_to_its_first_fix(rig, engine_on, database):
    """Garmin's Activate Approach: direct from present position to the
    approach's first fix, whatever the highlight is on."""
    engine_on()
    p, panel = rig(pages=FPL_FIRST)
    assert accepted(p, panel)
    assert press_and_answer(panel, fplpage.APR_ID) == ("ok", fplpage.APR_ID)
    assert database.read("FPLCMD")[0].split()[1:] == ["DTO", "4"]
    assert database.read("FPLSTATE")[0] == engine.STATE_DIRECT
    assert database.read("FPLACTLEG")[0] == 4


def test_activate_approach_with_no_approach_sends_nothing(rig, database, engine_on):
    engine_on()
    wps = route()[0][:3]
    write_route(database, wps, name="ENR", seq=2)
    p, panel = rig(pages=FPL_FIRST)
    assert accepted(p, panel)
    assert wait_for(lambda: tile(panel, fplpage.APR_ID)["color"] == fplpage.DISABLED_COLOR)
    before = database.read("FPLCMD")[0]
    assert press_and_answer(panel, fplpage.APR_ID) == ("alert", fplpage.APR_ID)
    assert database.read("FPLCMD")[0] == before
    assert wait_for(lambda: tile(panel, fplpage.STATUS_ID)["label"] == "NO APPROACH")


def test_suspend_then_resume(rig, engine_on, database):
    pl = engine_on()
    database.write("FPLCMD", "1 ACT 2")
    pl.thread._run_update_cycle()
    p, panel = rig(pages=FPL_FIRST)
    assert accepted(p, panel)
    assert wait_for(lambda: tile(panel, fplpage.SUSP_ID)["gauge"]["t"] == "SUSP")
    assert press_and_answer(panel, fplpage.SUSP_ID) == ("ok", fplpage.SUSP_ID)
    assert database.read("FPLCMD")[0].split()[1:] == ["SUSP"]
    pl.thread._run_update_cycle()
    assert database.read("FPLSTATE")[0] == engine.STATE_SUSP
    assert wait_for(lambda: tile(panel, fplpage.SUSP_ID)["gauge"]["t"] == "RESUME")
    assert press_and_answer(panel, fplpage.SUSP_ID) == ("ok", fplpage.SUSP_ID)
    assert database.read("FPLCMD")[0].split()[1:] == ["RESUME"]
    pl.thread._run_update_cycle()
    assert database.read("FPLSTATE")[0] == engine.STATE_LEG


def test_hold_activates_the_hold_the_engine_offers(rig, engine_on, database):
    pl = engine_on(hold_at=3)
    assert database.read("FPLHOLDSLOT")[0] == 3
    p, panel = rig(pages=FPL_FIRST)
    assert accepted(p, panel)
    assert wait_for(lambda: tile(panel, fplpage.HOLD_ID)["gauge"]["t"] == "BRAVO")
    entry = database.read("FPLHOLDENT")[0]
    assert tile(panel, fplpage.HOLD_ID)["label"] == (entry or "HOLD")
    assert press_and_answer(panel, fplpage.HOLD_ID) == ("ok", fplpage.HOLD_ID)
    assert database.read("FPLCMD")[0].split()[1:] == ["ACT", "3"]
    assert database.read("FPLACTLEG")[0] == 3
    pl.thread._run_update_cycle()
    # The hold is the active leg now: HOLD offers nothing more.
    assert wait_for(lambda: tile(panel, fplpage.HOLD_ID)["color"] == fplpage.DISABLED_COLOR)
    before = database.read("FPLCMD")[0]
    assert press_and_answer(panel, fplpage.HOLD_ID) == ("alert", fplpage.HOLD_ID)
    assert database.read("FPLCMD")[0] == before


def test_a_refused_command_flashes_red_and_shows_the_reason(rig, engine_on, database):
    """No leg is active, so the engine refuses SUSP with NO PLAN."""
    engine_on()
    assert database.read("FPLSTATE")[0] == engine.STATE_NONE
    p, panel = rig(pages=FPL_FIRST)
    assert accepted(p, panel)
    assert press_and_answer(panel, fplpage.SUSP_ID) == ("alert", fplpage.SUSP_ID)
    assert database.read("FPLCMDACK")[0] < 0
    msg = database.read("FPLMSG")[0]
    assert msg == "NO PLAN"
    assert wait_for(lambda: tile(panel, fplpage.STATUS_ID)["gauge"]["t"] == "REFUSED")
    assert tile(panel, fplpage.STATUS_ID)["label"] == msg[:24]
    assert tile(panel, fplpage.STATUS_ID)["color"] == fplpage.BAD_COLOR
    assert p.thread.counters["alerts"] >= 1


def test_the_feedback_waits_for_the_ack(rig, database, monkeypatch):
    """No engine: the press is answered only when FPLCMDACK names its seq,
    and an ack for another seq does not count."""
    monkeypatch.setattr(tessera.MainThread, "command_seconds", 5.0)
    for n, (ident, *_rest) in enumerate(ROUTE, start=1):
        database.write("FPL%dID" % n, ident)
    database.write("FPLCOUNT", 6)
    database.write("FPLLDSEQ", 3)
    database.write("FPLSEQ", 3)
    p, panel = rig(pages=FPL_FIRST)
    assert accepted(p, panel)
    assert panel.press(fplpage.DIRECT_ID)
    assert wait_for(lambda: database.read("FPLCMD")[0] == "1 DTO 1")
    time.sleep(0.3)
    assert panel.feedback == []
    assert tile(panel, fplpage.STATUS_ID)["gauge"]["t"] == "WAIT"
    database.write("FPLCMDACK", 7)  # someone else's command
    time.sleep(0.3)
    assert panel.feedback == []
    # A second press while the first waits is refused at once.
    assert press_and_answer(panel, fplpage.ACT_ID) == ("alert", fplpage.ACT_ID)
    database.write("FPLMSG", "")
    database.write("FPLCMDACK", 1)
    assert wait_for(lambda: panel.feedback[-1] == ("ok", fplpage.DIRECT_ID))
    assert wait_for(lambda: tile(panel, fplpage.STATUS_ID)["gauge"]["t"] == "DONE")


def test_no_answer_flashes_red_and_says_so(rig, database, monkeypatch):
    monkeypatch.setattr(tessera.MainThread, "command_seconds", 0.3)
    database.write("FPL1ID", "KAAA")
    database.write("FPLCOUNT", 1)
    database.write("FPLLDSEQ", 1)
    database.write("FPLSEQ", 1)
    p, panel = rig(pages=FPL_FIRST)
    assert accepted(p, panel)
    assert press_and_answer(panel, fplpage.DIRECT_ID) == ("alert", fplpage.DIRECT_ID)
    assert wait_for(lambda: tile(panel, fplpage.STATUS_ID)["gauge"]["t"] == "NO ACK")
    # A late ack changes nothing.
    database.write("FPLCMDACK", 1)
    time.sleep(0.2)
    assert tile(panel, fplpage.STATUS_ID)["gauge"]["t"] == "NO ACK"


def test_the_seq_follows_every_writer_on_the_bus(rig, engine_on, database):
    """pyEfis's FPL page and map write FPLCMD too: the panel takes the next
    seq after the highest one sent or answered."""
    engine_on()
    database.write("FPLCMD", "41 ACT 2")
    assert database.read("FPLCMDACK")[0] == 41
    p, panel = rig(pages=FPL_FIRST)
    assert accepted(p, panel)
    assert press_and_answer(panel, fplpage.SUSP_ID) == ("ok", fplpage.SUSP_ID)
    assert database.read("FPLCMD")[0] == "42 SUSP"
    database.write("FPLCMD", "50 RESUME")
    assert press_and_answer(panel, fplpage.SUSP_ID)[0] == "ok"
    assert database.read("FPLCMD")[0].split()[0] == "51"


def test_slot_commands_wait_for_the_engine_to_load_the_route(rig, engine_on, database):
    """FPLSEQ ahead of FPLLDSEQ: a commit in flight or refused.  A slot of
    that route is not a slot of the one the engine flies (AER-6322)."""
    engine_on()
    database.write("FPL2PT", "FC")  # a leg the engine refuses (PA4)
    database.write("FPLSEQ", 9)
    assert database.read("FPLLDSEQ")[0] == 1
    p, panel = rig(pages=FPL_FIRST)
    assert accepted(p, panel)
    before = database.read("FPLCMD")[0]
    for key_id in (fplpage.DIRECT_ID, fplpage.ACT_ID, fplpage.APR_ID):
        assert press_and_answer(panel, key_id) == ("alert", key_id)
    assert database.read("FPLCMD")[0] == before
    assert wait_for(lambda: tile(panel, fplpage.STATUS_ID)["label"] == "PLAN NOT LOADED")
    assert tile(panel, 1)["color"] == fplpage.DISABLED_COLOR


def test_the_gear_opens_the_system_menu(rig, database):
    rec = Recorder()
    database.callback_add("test", "SYSMENU", rec, None)
    p, panel = rig(pages=FPL_FIRST)
    assert accepted(p, panel)
    assert press_and_answer(panel, 18) == ("ok", 18)
    assert rec.calls == [("SYSMENU", True), ("SYSMENU", False)]


# -- the page alone ------------------------------------------------------------------


class Bus(dict):
    def __call__(self, key):
        return (self.get(key, 0), False, False, False, False, False)


def test_a_leg_far_away_asks_before_act():
    """FPACT1's question: the from-fix is over 500 NM away, so the first ACT
    press asks, and a second on the same slot within 5 s sends."""
    now = [100.0]
    page = FplPage({"kind": "flightplan"}, clock=lambda: now[0])
    bus = Bus(FPLCOUNT=3, FPLSEQ=1, FPLLDSEQ=1, LAT=0.0, LONG=0.0)
    bus.update(FPL1ID="FAR", FPL1LAT=10.0, FPL1LON=0.0, FPL2LAT=10.5, FPL2LON=0.0)
    page.knob(1, bus)
    assert page.highlight == 2
    assert page.command(fplpage.ACT_ID, bus) is None
    assert page.status[0] == "ACT?" and page.status[2] == "FROM FAR 600 NM"
    assert page.command(fplpage.ACT_ID, bus) == ("ACT", 2)
    # Too late: it asks again.
    assert page.command(fplpage.ACT_ID, bus) is None
    now[0] += 6
    assert page.command(fplpage.ACT_ID, bus) is None
    # Near: no question.
    bus.update(FPL1LAT=0.5)
    assert page.command(fplpage.ACT_ID, bus) == ("ACT", 2)


def test_the_suspend_key_names_what_resume_does():
    page = FplPage({"kind": "flightplan"})
    bus = Bus(FPLSTATE=1, FPLACTLEG=2)
    assert page._suspend(bus, 2, 1) == ("SUSP", "SUSP", "SUSPEND")
    bus.update(FPLSTATE=3)
    assert page._suspend(bus, 2, 3) == ("RESUME", "RESUME", "RESUME")
    bus.update(FPLSUSPMAP=1)
    assert page._suspend(bus, 2, 3) == ("RESUME", "MISSED", "FLY THE MISSED")
    bus.update(FPLSTATE=1, FPLSUSPMAP=0, FPLPHASE="HOLD", FPL2PT="HM")
    assert page._suspend(bus, 2, 1) == ("RESUME", "EXIT", "EXIT HOLD")


@pytest.mark.parametrize(
    "data",
    [
        {"kind": "flightplan", "keys": []},
        {"kind": "flightplan", "knob": 3},
        {"kind": "flightplan", "name": ""},
        {"kind": "radio"},
    ],
)
def test_flightplan_page_file_errors(tmp_path, data):
    path = tmp_path / "fpl.yaml"
    path.write_text(yaml.safe_dump(data))
    with pytest.raises(PageError):
        tessera.load_page(str(path))


def test_shipped_connection_has_the_flight_plan_page(database):
    with open(SHIPPED_CONNECTION) as f:
        cfg = yaml.safe_load(f)["tessera"]
    assert cfg["pages"][2] == {"file": "tessera/flightplan.yaml", "icon": ROUTE_ICON}
    cfg = dict(cfg, CONFIGPATH=os.path.abspath("src/fixgw/config"))
    cfg.pop("load"), cfg.pop("module")
    p = tessera.Plugin("tessera", cfg, {})
    page = p.pages[2]
    assert isinstance(page, FplPage)
    assert (page.name, page.focus, page.knob_key) == ("FPL", "TSBTN140", "ENC3")
    # It writes FPLCMD and two buttons, and nothing else.
    assert page.written_keys() == ["FPLCMD", "SYSMENU", "TSBTN140"]
