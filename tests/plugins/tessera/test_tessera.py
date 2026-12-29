"""Tessera plugin against the scripted panel (TESS1, AER-5754).

The plugin runs on its own thread with the real database and real pyserial,
talking to tests/plugins/tessera/panel.py over a pty.  Timings the protocol
fixes (the 4 s answer wait, the 2.5 s handshake) are shortened per test
through MainThread's class attributes; the 1 s ping is measured as shipped.
"""

import datetime
import json
import logging
import os
import re
import time

import pytest
import yaml

import fixgw.plugin as plugin_base
import fixgw.plugins.tessera as tessera
from fixgw.plugins.tessera import protocol
from fixgw.plugins.tessera.page import BAD_TEXT, Page, PageError

from tests.waiting import wait_until

from .panel import VIEWS, ScriptedPanel

# The TESS1 spike page, shipped as the first page until XPDR2 took its rail
# slot (AER-8519): the plugin tests keep it as their general page.
SPIKE_PAGE = "tests/plugins/tessera/spike_page.yaml"
SHIPPED_MAP = "src/fixgw/config/tessera/map.yaml"
SHIPPED_CONNECTION = "src/fixgw/config/connections/tessera.yaml"
MAP_ICON = "lc:e110"  # Lucide "map"



class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, key, value, udata):
        self.calls.append((key, value[0]))


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(tessera.MainThread, "ack_seconds", 0.5)
    monkeypatch.setattr(tessera.MainThread, "handshake_seconds", 0.5)


@pytest.fixture
def rig(database, tmp_path, fast):
    """make(page=..., pages=[(page, icon), ...], **panel_kwargs) ->
    (plugin, panel); torn down after.  A page is a dict or a file path."""
    made = []

    def write(page, name="page.yaml"):
        if isinstance(page, dict):
            path = tmp_path / name
            path.write_text(yaml.safe_dump(page))
            page = str(path)
        return os.path.abspath(page)

    def make(page=SPIKE_PAGE, config=None, pages=None, **panel_kwargs):
        link = str(tmp_path / "ttyTESSERA")
        panel = ScriptedPanel(link, **panel_kwargs)
        cfg = {
            "port": link,
            "reconnect_interval": 0.1,
            "identify_interval": 60,
        }
        if pages is None:
            cfg["page"] = write(page)
        else:
            cfg["pages"] = [
                dict(
                    {"file": write(pg, "page%d.yaml" % n)},
                    **({"icon": icon} if icon else {}),
                )
                for n, (pg, icon) in enumerate(pages)
            ]
        cfg.update(config or {})
        p = tessera.Plugin("tessera", cfg, {})
        p.run()
        made.append((p, panel))
        return p, panel

    yield make
    for p, panel in made:
        p.stop()
        panel.close()


def accepted(p, panel, n=1):
    return wait_until(
        lambda: panel.layouts_accepted >= n and p.thread.counters["acks"] >= n
    )


# -- handshake ---------------------------------------------------------------


def test_handshake_accepts_tessera_p4_protocol_4(rig):
    p, panel = rig()
    assert accepted(p, panel)
    assert panel.lines()[0][1] == '{"cmd":"get_info"}'
    assert p.thread.connected and p.thread.boot_id == 1234
    assert [k["id"] for k in panel.layout] == list(range(1, 13)) + [18]
    assert p.get_status()["Firmware"] == "0.9.0"


def test_handshake_accepts_the_v3_chip_build(rig):
    # TESS2's board 1, an ESP32-P4 v3.2 on Tessera 1.2.12, answers with this id.
    p, panel = rig(board="tessera-p4-v3", firmware="1.2.12")
    assert accepted(p, panel)
    assert p.thread.connected and p.thread.counters["refused"] == 0
    assert p.get_status()["Firmware"] == "1.2.12"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"board": "esp32-other"},
        {"board": "tessera-s3-ws7"},
        {"protocol": 3},
        {"protocol": 5},
        {"protocol": "4"},
    ],
    ids=[
        "other-board",
        "other-tessera-board",
        "protocol-3",
        "protocol-5",
        "protocol-as-text",
    ],
)
def test_handshake_refuses_other_devices_and_retries(rig, kwargs):
    p, panel = rig(**kwargs)
    wait_until(lambda: p.thread.counters["refused"] >= 2)
    assert not p.thread.connected
    assert panel.lines("AD_CFG") == [] and panel.lines("AD_PING") == []
    assert len(panel.lines('{"cmd":"get_info"}')) >= 2


def test_silent_device_is_not_a_panel(rig):
    p, panel = rig()
    panel.silent = True
    p2_errors = lambda: "did not identify" in p.thread.last_error  # noqa: E731
    # The first handshake may already have finished; force a fresh one.
    panel.unplug()
    panel.plug()
    wait_until(p2_errors)
    assert not p.thread.connected


def test_early_press_from_an_earlier_session_is_dropped(rig, database):
    rec = Recorder()
    database.callback_add("test", "TSBTN12", rec, None)
    p, panel = rig()
    assert accepted(p, panel)
    panel.unplug()
    panel.plug()
    # A press sent before the handshake answer belongs to the old session:
    # it is never answered and writes nothing.
    panel.press_before_info = 3
    wait_until(lambda: p.thread.counters["connects"] == 2)
    assert accepted(p, panel, 2)
    time.sleep(0.2)  # Behaviour under test: the old press must stay unanswered.
    assert panel.press_before_info is None  # it was sent
    assert panel.feedback == [] and rec.calls == []
    assert p.thread.counters["presses"] == 0


# -- ping ----------------------------------------------------------------------


def test_ping_every_second(rig):
    p, panel = rig()
    assert accepted(p, panel)
    time.sleep(4.2)  # Behaviour under test: the 1 s ping period, over four pings.
    pings = [t for t, _ in panel.lines("AD_PING")]
    gaps = [b - a for a, b in zip(pings, pings[1:])]
    assert len(pings) >= 4
    assert all(0.9 <= g <= 1.2 for g in gaps), gaps


def test_pings_continue_while_a_push_waits_for_its_answer(rig, monkeypatch):
    monkeypatch.setattr(tessera.MainThread, "ack_seconds", 3.0)
    p, panel = rig(ignore_cfg_end=1)
    wait_until(
        lambda: p.thread.counters["acks"] == 1, timeout=5
    )  # answered after the resend at 3 s
    pings = [t for t, _ in panel.lines("AD_PING")]
    first_end = panel.lines("AD_CFG_END")[0][0]
    assert sum(1 for t in pings if first_end < t < first_end + 3.0) >= 2


# -- the clock (TESS4) ---------------------------------------------------------

TIME_LINE = re.compile(r"^AD_TIME \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2} 24h$")


def test_clock_is_set_to_utc_in_24_hour_form_on_connect(rig):
    p, panel = rig(clock_12h=True)  # an earlier host left the panel on 12h
    assert accepted(p, panel)
    wait_until(lambda: panel.clock is not None)
    sent = panel.lines("AD_TIME")
    assert len(sent) == 1 and TIME_LINE.match(sent[0][1]), sent
    # The host's UTC, with no zone marker: the panel shows what it is sent.
    utc = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    assert abs((utc - panel.clock).total_seconds()) < 2
    assert panel.clock_12h is False
    assert "AD_TIME OK" in panel.answers
    assert p.thread.counters["clock_sets"] == 1


def test_clock_line_is_utc_even_for_an_aware_local_time():
    local = datetime.datetime(
        2026, 11, 30, 18, 5, 9, tzinfo=datetime.timezone(datetime.timedelta(hours=-6))
    )
    utc = local.astimezone(datetime.timezone.utc)
    assert protocol.time_line(utc) == "AD_TIME 2026-12-01T00:05:09 24h"


def test_clock_is_sent_again_every_interval(rig, monkeypatch):
    monkeypatch.setattr(tessera.MainThread, "time_interval", 0.5)
    p, panel = rig()
    assert accepted(p, panel)
    time.sleep(2.2)  # Behaviour under test: the 0.5 s clock interval, over four sends.
    sent = [t for t, _ in panel.lines("AD_TIME")]
    gaps = [b - a for a, b in zip(sent, sent[1:])]
    assert len(sent) >= 4
    assert all(0.45 <= g <= 0.7 for g in gaps), gaps


def test_clock_interval_ships_as_ten_minutes():
    assert tessera.MainThread.time_interval == 600.0


def test_clock_is_sent_again_after_a_restart_behind_an_open_port(rig):
    p, panel = rig(config={"identify_interval": 0.3})
    assert accepted(p, panel)
    wait_until(lambda: panel.clock is not None)
    panel.reboot(boot_id=42, replug=False)  # the restart clears the panel's clock
    wait_until(lambda: p.thread.boot_id == 42)
    wait_until(lambda: panel.clock is not None)
    assert len(panel.lines("AD_TIME")) == 2
    assert p.thread.counters["connects"] == 1


def test_clock_is_sent_again_on_reconnect(rig):
    p, panel = rig()
    assert accepted(p, panel)
    panel.reboot(boot_id=5678)
    wait_until(lambda: p.thread.counters["connects"] == 2)
    wait_until(lambda: panel.clock is not None)
    assert len(panel.lines("AD_TIME")) == 2


def test_a_refused_clock_is_logged_once_and_the_link_stays_up(rig, caplog):
    p, panel = rig()
    assert accepted(p, panel)
    p.thread.utcnow = lambda: datetime.datetime(1970, 1, 1)  # an unset host clock
    p.thread.time_due = 0.0
    p.thread.time_interval = 0.2
    wait_until(lambda: panel.answers.count("AD_TIME INVALID") >= 2)
    assert p.thread.connected and p.thread.counters["connects"] == 1
    refused = [
        r
        for r in caplog.records
        if "refused the host's clock" in r.message and r.levelno >= logging.WARNING
    ]
    assert len(refused) == 1  # repeats go to debug


# -- the page push -------------------------------------------------------------


def long_page(n=18):
    return {
        "keys": [
            {"id": i, "label": "KEY %02d LONG LABEL TEXT" % i, "show": "BARO"}
            for i in range(1, n + 1)
        ]
    }


def test_page_goes_in_380_character_chunks(rig):
    p, panel = rig(page=long_page())
    assert accepted(p, panel)
    begin = panel.lines("AD_CFG_BEGIN")
    data = panel.lines("AD_CFG_DATA ")
    end = panel.lines("AD_CFG_END")
    assert len(begin) == 1 and len(end) == 1
    assert begin[0][0] <= data[0][0] and data[-1][0] <= end[0][0]
    chunks = [line[len("AD_CFG_DATA ") :] for _, line in data]
    assert len(chunks) > 1
    assert (
        all(len(c) == protocol.CFG_CHUNK for c in chunks[:-1])
        and 0 < len(chunks[-1]) <= protocol.CFG_CHUNK
    )
    payload = "".join(chunks)
    assert json.loads(payload)["buttons"][17]["label"] == "KEY 18 LONG LABEL TEXT"
    assert all(len(line.encode()) <= protocol.LINE_MAX for _, line in panel.lines())


def test_unanswered_page_is_sent_once_more_after_the_wait(rig):
    p, panel = rig(ignore_cfg_end=1)
    assert accepted(p, panel)
    ends = [t for t, _ in panel.lines("AD_CFG_END")]
    assert len(ends) == 2
    assert 0.45 <= ends[1] - ends[0] <= 0.8
    assert p.thread.counters["resends"] == 1
    assert len(panel.lines("AD_CFG_BEGIN")) == 2


def test_page_unanswered_twice_resets_the_link(rig):
    p, panel = rig(ignore_cfg_end=2)
    wait_until(
        lambda: p.thread.counters["connects"] >= 2 and p.thread.counters["acks"] >= 1, timeout=5
    )
    assert "did not answer the page twice" in p.thread.last_error
    assert p.thread.counters["resends"] == 1


def test_invalid_answer_stops_pushes_and_presses(rig, database):
    page = {
        "keys": [
            {"id": 1, "label": "BARO", "show": "BARO", "color": "amber"},
            {"id": 2, "label": "UP", "text": "+", "press": {"pulse": "TSBTN12"}},
        ]
    }
    p, panel = rig(page=page)
    wait_until(lambda: p.thread.counters["invalid"] == 1)
    assert panel.answers[-1] == "AD_CFG_END INVALID"
    database.write("BARO", 30.10)
    time.sleep(0.4)  # Behaviour under test: no push may follow an INVALID answer.
    assert len(panel.lines("AD_CFG_END")) == 1  # the same answer would come back
    assert p.thread.counters["resends"] == 0


def test_too_big_answer_is_reported(rig):
    p, panel = rig(page=long_page(), layout_max=1000)
    wait_until(lambda: p.thread.counters["too_big"] == 1)
    assert panel.answers[-1] == "AD_CFG_END TOO_BIG 1000"
    assert p.thread.rejected and p.thread.counters["resends"] == 0


def test_a_page_over_8192_bytes_is_never_sent(rig, monkeypatch):
    monkeypatch.setattr(protocol, "LAYOUT_MAX", 500)
    p, panel = rig(page=long_page())
    wait_until(lambda: p.thread.rejected)
    assert panel.lines("AD_CFG") == []


# -- live values ---------------------------------------------------------------


def tile(panel, key_id):
    return next(k for k in panel.layout if k["id"] == key_id)


def test_a_changed_value_is_pushed_in_place(rig, database):
    p, panel = rig()
    assert accepted(p, panel)
    database.write("BARO", 30.12)
    wait_until(lambda: tile(panel, 1)["gauge"]["t"] == "30.12")
    database.write("HEADBUG", 7.0)
    wait_until(lambda: tile(panel, 4)["gauge"]["t"] == "007")
    # Only label, colour and gauge text changed: the panel never rebuilt the
    # grid, so a press waiting for feedback would have survived.
    assert panel.rebuilds == 1


def test_map_range_shows_the_range_in_nm(rig, database):
    """MAPNM1 (AER-6954): MAPRANGE is the map's range in NM, and the shipped
    database starts it at 10, so key 10 reads "10 NM" at boot on any
    screen.  As a rung index it read "2"."""
    p, panel = rig()
    assert accepted(p, panel)
    assert tile(panel, 10)["gauge"]["t"] == "10 NM"
    database.write("MAPRANGE", 59.6)      # a free knob zoom, as pyEfis publishes
    wait_until(lambda: tile(panel, 10)["gauge"]["t"] == "60 NM")
    database.write("MAPRANGE", 2000.0)    # the Beelink ladder's longest rung
    wait_until(lambda: tile(panel, 10)["gauge"]["t"] == "2000 NM")


def test_cdi_src_shows_the_source_by_name(rig, database):
    """TESS2 (AER-6622): key 9 showed the fixed text SRC; Bill asked for the
    source itself, named as pyEfis's NAVSRC annunciator names it."""
    p, panel = rig()
    assert accepted(p, panel)
    for value, name in ((0.0, "VLOC1"), (1.0, "VLOC2"), (2.0, "GPS")):
        database.write("NAVSRC", value)
        wait_until(lambda: tile(panel, 9)["gauge"]["t"] == name)
    assert panel.rebuilds == 1


@pytest.mark.parametrize(
    "value, text",
    [(1.0, "VLOC2"), (0.9999, "VLOC2"), (3, "GPS2"), (2.6, "GPS2"), (7.0, "7.0")],
)
def test_enum_names_the_nearest_whole_number_else_formats(value, text):
    key = Page(
        {
            "keys": [
                {
                    "id": 1,
                    "label": "SRC",
                    "show": "NAVSRC",
                    "enum": {0: "VLOC1", 1: "VLOC2", 2: "GPS", 3: "GPS2"},
                }
            ]
        }
    ).by_id[1]
    tile = key.tile(lambda _key: (value, False, False, False, False))
    assert tile["gauge"]["t"] == text
    assert tile["color"] == "#FFFFFF"


def test_bad_value_shows_dashes_without_a_rebuild(rig, database):
    p, panel = rig()
    assert accepted(p, panel)
    database.get_raw_item("BARO").bad = True
    wait_until(lambda: tile(panel, 1)["gauge"]["t"] == BAD_TEXT)
    assert tile(panel, 1)["color"] == "#FF3030"
    assert panel.rebuilds == 1


def test_an_unchanged_value_is_not_pushed_again(rig, database):
    p, panel = rig()
    assert accepted(p, panel)
    for _ in range(5):
        database.write("BARO", 29.92)
    time.sleep(0.4)  # Behaviour under test: an unchanged value must not be pushed.
    assert len(panel.lines("AD_CFG_BEGIN")) == 1


# -- presses -------------------------------------------------------------------


def test_press_writes_its_fix_key_and_answers_ok(rig, database):
    rec = Recorder()
    database.callback_add("test", "TSBTN12", rec, None)
    p, panel = rig()
    assert accepted(p, panel)
    assert panel.press(3)
    wait_until(lambda: panel.feedback == [("ok", 3)])
    assert rec.calls == [("TSBTN12", True), ("TSBTN12", False)]


def test_press_on_a_key_without_an_action_flashes_red(rig, database):
    p, panel = rig()
    assert accepted(p, panel)
    before = database.writers()
    assert panel.press(8)                  # CRS: shown, no press
    wait_until(lambda: panel.feedback == [("alert", 8)])
    assert database.writers() == before


def test_long_press_writes_nothing(rig, database):
    rec = Recorder()
    database.callback_add("test", "TSBTN12", rec, None)
    p, panel = rig()
    assert accepted(p, panel)
    panel.press(3, hold=True)
    wait_until(lambda: panel.feedback == [("alert", 3)])
    assert rec.calls == []


def test_press_before_the_panel_accepted_the_page_writes_nothing(rig, database):
    """The panel shows the layout it saved until it accepts the host's page: a
    press on it must not run the host page's action for that id."""
    rec = Recorder()
    database.callback_add("test", "TSBTN12", rec, None)
    p, panel = rig(ignore_cfg_end=99)
    panel.layout = [{"id": 3, "label": "SAVED"}]
    wait_until(lambda: p.thread.connected)
    panel.press(3)
    wait_until(lambda: panel.feedback == [("alert", 3)])
    assert rec.calls == []


def test_a_press_writes_no_key_the_page_file_does_not_name(rig, database):
    """DoD 2: press every key id the panel can report, on the page or not."""
    page = Page.load(SPIKE_PAGE)
    p, panel = rig()
    assert accepted(p, panel)
    before = {k: list(v) for k, v in database.writers().items()}
    for key_id in range(1, protocol.MAX_KEYS + 1):
        if not panel.press(key_id):
            # Not on the page: the firmware would send nothing, so inject the
            # event a confused panel might send anyway.
            panel.send(
                json.dumps(
                    {
                        "type": "deck_event",
                        "id": 900 + key_id,
                        "button": key_id,
                        "label": "X",
                    }
                )
            )
    wait_until(lambda: len(panel.feedback) == protocol.MAX_KEYS)
    written = {
        k
        for k, v in database.writers().items()
        if "tessera" in v and "tessera" not in before.get(k, [])
    }
    assert written == set(page.written_keys())
    assert written <= set(page.named_keys())
    assert sorted(i for kind, i in panel.feedback if kind == "ok") == [
        k.id for k in page.keys if k.press
    ]


def test_the_hdg_bug_key_pulses_pyefis_heading_bug_focus_button(rig, database):
    """TESS2b (AER-6630): key 4 shows the bug and a press pulses TSBTN132,
    pyEfis's heading-bug-focus button, which gives its knob to the bug."""
    rec = Recorder()
    database.callback_add("test", "TSBTN132", rec, None)
    p, panel = rig()
    assert accepted(p, panel)
    panel.press(4)
    wait_until(lambda: ("ok", 4) in panel.feedback)
    assert rec.calls == [("TSBTN132", True), ("TSBTN132", False)]



@pytest.mark.parametrize(
    "key_id, pulsed", [(10, "TSBTN139"), (11, "TSBTN137"), (12, "TSBTN138")]
)
def test_the_range_keys_pulse_pyefis_map_range_buttons(rig, database, key_id, pulsed):
    """TESS2 (AER-6622): the panel had no way to change the map range.  Key
    10 pulses pyEfis's map-range-focus button (the knob zooms the map), and
    keys 11 and 12 its map-range-down and map-range-up buttons."""
    rec = Recorder()
    database.callback_add("test", pulsed, rec, None)
    p, panel = rig()
    assert accepted(p, panel)
    panel.press(key_id)
    wait_until(lambda: ("ok", key_id) in panel.feedback)
    assert rec.calls == [(pulsed, True), (pulsed, False)]


# The shipped map page (TESS9): id -> (name, shown key, pulsed key, lamp).
# The name is a plain key's label or a lamp's centre.  Every press pulses a
# pyEfis map button's slot (MAPCTL2, doc/map_keys.md), and every key shows
# the map key the button writes, never the press.
MAP_KEYS = {
    1: ("MAP RANGE", "MAPRANGE", "TSBTN139", False),
    2: ("RANGE", None, "TSBTN137", False),
    3: ("RANGE", None, "TSBTN138", False),
    4: ("STYLE", "MAPSTYLE", "TSBTN159", False),
    5: ("RADAR", "MAPRADAR", "TSBTN160", True),
    6: ("METAR", "MAPMETAR", "TSBTN161", True),
    7: ("APT", "MAPAIRPORTS", "TSBTN153", True),
    8: ("WPT", "MAPFIXES", "TSBTN154", True),
    9: ("NAVS", "MAPNAVAIDS", "TSBTN155", True),
    10: ("AWY", "MAPAIRWAYS", "TSBTN156", True),
    11: ("ROADS", "MAPROADS", "TSBTN157", True),
    12: ("RIVERS", "MAPRIVERS", "TSBTN158", True),
    13: ("TFC", "MAPTRAFFIC", "TSBTN162", True),  # MAPCTL3
    14: ("ARSPC", "MAPAIRSPACE", "TSBTN163", True),  # AIRSP5
    15: ("ORIENT", "MAPORIENT", "TSBTN166", False),  # MAPORIENT1
    16: ("ND", "MAPNDMODE", "TSBTN167", False),  # TESSND1
    18: ("MENU", None, "SYSMENU", False),
}
MAP_LAMPS = [k for k, v in MAP_KEYS.items() if v[3]]
MAP_IDS = sorted(MAP_KEYS)


def test_the_map_page_has_a_key_per_layer_and_no_declutter():
    """TESS9 (AER-7530): the shipped map page's keys, what each shows and
    what each press pulses.  DECLUTTER left the head: no key shows MAPDCLTR
    or pulses TSBTN150, the glass DCLTR button's slot."""
    page = Page.load(SHIPPED_MAP)
    assert page.name == "MAP" and page.focus == "TSBTN139"
    got = {
        k.id: (
            k.text if k.lamp else k.label,
            k.lamp[0] if k.lamp else k.show,
            k.press[1],
            bool(k.lamp),
        )
        for k in page.keys
    }
    assert got == MAP_KEYS
    assert all(k.press[0] == "pulse" for k in page.keys)
    assert all(k.lamp[1] is None for k in page.keys if k.lamp)  # lit while true
    assert "MAPDCLTR" not in page.named_keys()
    assert "TSBTN150" not in page.named_keys()


def test_each_map_key_pulses_its_pyefis_button(rig, database):
    """TESS9: a press pulses the key's pyEfis button slot, True then False,
    and nothing else.  One rig for every key: the database fixture reloads
    the whole database per test."""
    rec = Recorder()
    for _name, _shown, pulsed, _lamp in MAP_KEYS.values():
        database.callback_add("test", pulsed, rec, None)
    p, panel = rig(page=SHIPPED_MAP)
    assert accepted(p, panel)
    for key_id, (_name, _shown, pulsed, _lamp) in MAP_KEYS.items():
        del rec.calls[:]
        panel.press(key_id)
        wait_until(lambda: ("ok", key_id) in panel.feedback)
        assert rec.calls == [(pulsed, True), (pulsed, False)], key_id


def test_a_layer_lamp_follows_its_key_not_the_press(rig, database):
    """TESS9: a layer key is lit, a full green ring over ON, while its layer
    key is true, and dark, an empty ring over OFF, while it is false.  The
    lamp changes in place, and a press alone changes nothing: pyEfis's
    button writes the layer key, and no pyEfis runs here."""

    def look(key_id, on):
        text = MAP_KEYS[key_id][0]
        return {
            "id": key_id,
            "label": "ON" if on else "OFF",
            "color": "#00FF00" if on else "#FFFFFF",
            "gauge": {
                "p": 100 if on else 0,
                "t": " %s " % text if len(text) in (4, 5) else text,
            },
        }

    for key_id in MAP_LAMPS:
        database.write(MAP_KEYS[key_id][1], False)
    p, panel = rig(page=SHIPPED_MAP)
    assert accepted(p, panel)
    for key_id in MAP_LAMPS:
        shown = MAP_KEYS[key_id][1]
        assert tile(panel, key_id) == look(key_id, False)
        database.write(shown, True)
        wait_until(lambda: tile(panel, key_id) == look(key_id, True))
        panel.press(key_id)
        wait_until(lambda: ("ok", key_id) in panel.feedback)
        assert tile(panel, key_id) == look(key_id, True)
        database.write(shown, False)
        wait_until(lambda: tile(panel, key_id) == look(key_id, False))
    assert panel.rebuilds == 1


def test_the_style_key_names_the_map_style(rig, database):
    """TESS9: key 4 shows MAPSTYLE as STD (0, standard), NAV (1, nav
    only) or VFR (2, the VFR chart, CHARTSTYLE1), pyEfis's map-style
    button's own words, and is never lit."""
    database.write("MAPSTYLE", 0)
    p, panel = rig(page=SHIPPED_MAP)
    assert accepted(p, panel)
    assert tile(panel, 4)["label"] == "STYLE"
    assert tile(panel, 4)["gauge"] == {"p": 0, "t": "STD"}
    database.write("MAPSTYLE", 1)
    wait_until(lambda: tile(panel, 4)["gauge"] == {"p": 0, "t": "NAV"})
    database.write("MAPSTYLE", 2)
    wait_until(lambda: tile(panel, 4)["gauge"] == {"p": 0, "t": "VFR"})
    assert panel.rebuilds == 1


def test_the_orient_key_names_the_map_orientation(rig, database):
    """MAPORIENT1: key 15 shows MAPORIENT as TRK UP (0) or N UP (1), is
    never lit, and changes in place when pyEfis's map-orientation button
    writes the key.  A press alone changes nothing: no pyEfis runs here."""
    database.write("MAPORIENT", 0)
    p, panel = rig(page=SHIPPED_MAP)
    assert accepted(p, panel)
    assert tile(panel, 15)["label"] == "ORIENT"
    assert tile(panel, 15)["gauge"] == {"p": 0, "t": "TRK UP"}
    panel.press(15)
    wait_until(lambda: ("ok", 15) in panel.feedback)
    assert tile(panel, 15)["gauge"] == {"p": 0, "t": "TRK UP"}
    database.write("MAPORIENT", 1)
    wait_until(lambda: tile(panel, 15)["gauge"] == {"p": 0, "t": "N UP"})
    database.write("MAPORIENT", 0)
    wait_until(lambda: tile(panel, 15)["gauge"] == {"p": 0, "t": "TRK UP"})
    assert panel.rebuilds == 1


def test_the_nd_key_names_the_nd_mode(rig, database):
    """TESSND1: key 16 shows MAPNDMODE as OFF (0), ARC (1, expanded) or CTR
    (2), is never lit, and changes in place when pyEfis's map-ND button
    writes the key.  A press alone changes nothing: no pyEfis runs here, and
    the press is pyEfis's to step."""
    database.write("MAPNDMODE", 0)
    p, panel = rig(page=SHIPPED_MAP)
    assert accepted(p, panel)
    assert tile(panel, 16)["label"] == "ND"
    assert tile(panel, 16)["gauge"] == {"p": 0, "t": "OFF"}
    panel.press(16)
    wait_until(lambda: ("ok", 16) in panel.feedback)
    assert tile(panel, 16)["gauge"] == {"p": 0, "t": "OFF"}
    for mode, word in ((1, "ARC"), (2, "CTR"), (0, "OFF")):
        database.write("MAPNDMODE", mode)
        wait_until(lambda: tile(panel, 16)["gauge"] == {"p": 0, "t": word})
    assert panel.rebuilds == 1


def test_the_nd_key_shows_the_mode_set_whatever_the_orientation(rig, database):
    """TESSND1 with MAPORIENT2: north up draws an ARC setting as the CTR rose,
    but MAPNDMODE keeps the mode set, and so does the key."""
    database.write("MAPNDMODE", 1)
    database.write("MAPORIENT", 0)
    p, panel = rig(page=SHIPPED_MAP)
    assert accepted(p, panel)
    assert tile(panel, 16)["gauge"] == {"p": 0, "t": "ARC"}
    database.write("MAPORIENT", 1)
    wait_until(lambda: tile(panel, 15)["gauge"] == {"p": 0, "t": "N UP"})
    assert tile(panel, 16)["gauge"] == {"p": 0, "t": "ARC"}


def test_the_nd_key_greys_arc_only_under_north_up(rig, database):
    """NDNUP1: under N UP (MAPORIENT 1) a held ARC is drawn grey, since the
    map draws it as the CTR rose, and still reads ARC.  OFF and CTR, and ARC
    under TRK UP, are white as before.  It changes in place both ways."""
    database.write("MAPNDMODE", 1)
    database.write("MAPORIENT", 0)
    p, panel = rig(page=SHIPPED_MAP)
    assert accepted(p, panel)
    white = {"id": 16, "label": "ND", "color": "#FFFFFF"}
    assert tile(panel, 16) == dict(white, gauge={"p": 0, "t": "ARC"})
    database.write("MAPORIENT", 1)
    wait_until(lambda: tile(panel, 16)["color"] == "#6E7681")
    assert tile(panel, 16) == dict(
        white, color="#6E7681", gauge={"p": 0, "t": "ARC"}
    )
    for mode, word in ((2, "CTR"), (0, "OFF")):
        database.write("MAPNDMODE", mode)
        wait_until(lambda: tile(panel, 16) == dict(white, gauge={"p": 0, "t": word}))
    database.write("MAPNDMODE", 1)
    wait_until(lambda: tile(panel, 16)["gauge"] == {"p": 0, "t": "ARC"})
    assert tile(panel, 16)["color"] == "#6E7681"
    database.write("MAPORIENT", 0)
    wait_until(lambda: tile(panel, 16) == dict(white, gauge={"p": 0, "t": "ARC"}))
    assert panel.rebuilds == 1


def test_the_nd_key_press_pulses_while_arc_is_grey(rig, database):
    """NDNUP1: a grey ARC is still a key: a press pulses pyEfis's map-ND
    button, which steps on to CTR.  The head writes nothing else."""
    rec = Recorder()
    database.callback_add("test", "TSBTN167", rec, None)
    database.write("MAPNDMODE", 1)
    database.write("MAPORIENT", 1)
    p, panel = rig(page=SHIPPED_MAP)
    assert accepted(p, panel)
    assert tile(panel, 16)["color"] == "#6E7681"
    panel.press(16)
    wait_until(lambda: ("ok", 16) in panel.feedback)
    assert rec.calls == [("TSBTN167", True), ("TSBTN167", False)]


def _grey_read(values):
    def read(key):
        value, old, bad, fail = values[key]
        return value, False, old, bad, fail

    return read


@pytest.mark.parametrize(
    "orient, color",
    [
        ((1, False, False, False), "#6E7681"),
        ((0, False, False, False), "#FFFFFF"),
        ((1, True, False, False), "#FFFFFF"),
        ((1, False, True, False), "#FFFFFF"),
        ((1, False, False, True), "#FFFFFF"),
    ],
    ids=["n-up", "trk-up", "orient-old", "orient-bad", "orient-failed"],
)
def test_grey_needs_the_other_key_good(orient, color):
    """NDNUP1: an orientation not known greys nothing, so the key looks as
    it did before the field."""
    page = Page.load(SHIPPED_MAP)
    key = page.by_id[16]
    read = _grey_read({"MAPNDMODE": (1, False, False, False), "MAPORIENT": orient})
    assert key.tile(read)["color"] == color


def test_a_stale_nd_value_stays_amber_under_north_up():
    """NDNUP1: old is the louder warning: a stale ARC reads amber, not grey."""
    key = Page.load(SHIPPED_MAP).by_id[16]
    read = _grey_read(
        {"MAPNDMODE": (1, True, False, False), "MAPORIENT": (1, False, False, False)}
    )
    assert key.tile(read)["color"] == "#FFB000"


def test_the_map_page_redraws_on_the_orientation_for_the_nd_key():
    """NDNUP1: MAPORIENT is a shown key of key 16, so its change redraws ND."""
    key = Page.load(SHIPPED_MAP).by_id[16]
    assert key.shown_keys() == ["MAPNDMODE", "MAPORIENT"]
    assert key.written_keys() == ["TSBTN167"]


@pytest.mark.parametrize(
    "grey",
    [
        {"value": 1, "while": "MAPORIENT"},
        {"value": 1, "while": "MAPORIENT", "is": 1, "label": "X"},
        {"value": 3, "while": "MAPORIENT", "is": 1},
        {"value": "1", "while": "MAPORIENT", "is": 1},
        {"value": 1, "while": "", "is": 1},
        {"value": 1, "while": "MAPORIENT", "is": "1"},
        [1, "MAPORIENT", 1],
    ],
    ids=[
        "no-is",
        "extra-field",
        "value-not-in-enum",
        "value-not-int",
        "empty-while",
        "is-not-int",
        "not-a-mapping",
    ],
)
def test_a_malformed_grey_is_refused(grey):
    key = {"id": 16, "label": "ND", "show": "MAPNDMODE", "enum": {0: "OFF", 1: "ARC"}}
    with pytest.raises(PageError):
        Page({"keys": [dict(key, grey=grey)]})


@pytest.mark.parametrize(
    "key",
    [
        {"id": 1, "label": "ND", "show": "MAPNDMODE"},
        {"id": 1, "label": "ND", "text": "ARC"},
        {"id": 1, "label": "ND", "show": "MAPNDMODE", "enum": {1: "ARC"}, "caution": [1]},
        {"id": 1, "text": "ARC", "press": {"pulse": "TSBTN167", "from": "MAPNDMODE"}},
    ],
    ids=["no-enum", "text", "with-caution", "lamp"],
)
def test_grey_is_only_for_an_enum_value_key(key):
    grey = {"value": 1, "while": "MAPORIENT", "is": 1}
    with pytest.raises(PageError):
        Page({"keys": [dict(key, grey=grey)]})


def test_a_station_key_in_grey_needs_the_page_stations():
    key = {"id": 1, "label": "ND", "show": "MAPNDMODE", "enum": {1: "ARC"}}
    grey = {"value": 1, "while": "AUD{s}MIC", "is": 1}
    with pytest.raises(PageError, match="stations"):
        Page({"keys": [dict(key, grey=grey)]})


@pytest.mark.parametrize(
    "press",
    [
        {"pulse": "MAPROADS", "from": ""},
        {"pulse": "MAPROADS", "from": "MAPROADS", "value": "1"},
        {"pulse": "MAPROADS", "from": "MAPROADS", "verb": "X"},
    ],
    ids=["empty-from", "value-not-int", "pulse-and-verb"],
)
def test_a_pulse_lamp_is_refused_when_malformed(press):
    with pytest.raises(PageError):
        Page({"keys": [{"id": 1, "text": "ROADS", "press": press}]})


def test_the_baro_key_pulses_pyefis_baro_focus_button(rig, database):
    """TESS2 (AER-6622): key 1 shows BARO and a press pulses TSBTN136,
    pyEfis's baro-focus button. On the bench it had no press and flashed
    red, so the knob could reach baro only through a touch on the glass."""
    rec = Recorder()
    database.callback_add("test", "TSBTN136", rec, None)
    p, panel = rig()
    assert accepted(p, panel)
    panel.press(1)
    wait_until(lambda: ("ok", 1) in panel.feedback)
    assert rec.calls == [("TSBTN136", True), ("TSBTN136", False)]


def test_the_menu_key_is_a_gear_that_pulses_pyefis_sysmenu(rig, database):
    """MENU1b (AER-6704): key 18 is a gear, and a press pulses SYSMENU, the
    key whose rising edge opens pyEfis's system menu (MENU1, AER-5892)."""
    rec = Recorder()
    database.callback_add("test", "SYSMENU", rec, None)
    p, panel = rig()
    assert accepted(p, panel)
    gear = tile(panel, 18)
    assert gear["label"] == "MENU"
    assert gear["icon"] == "settings"
    # The firmware draws the icon only on a key with no gauge (ui.cpp build_keys).
    assert "gauge" not in gear
    panel.press(18)
    wait_until(lambda: ("ok", 18) in panel.feedback)
    assert rec.calls == [("SYSMENU", True), ("SYSMENU", False)]


# -- reconnect -----------------------------------------------------------------


def test_reconnects_after_an_unplug_and_pushes_the_page_again(rig, database):
    rec = Recorder()
    database.callback_add("test", "TSBTN129", rec, None)
    p, panel = rig()
    assert accepted(p, panel)
    panel.unplug()
    wait_until(lambda: not p.thread.connected)
    time.sleep(0.3)  # Behaviour under test: unplugged for a few reconnect attempts.
    panel.plug()
    wait_until(lambda: p.thread.counters["connects"] == 2)
    assert accepted(p, panel, 2)
    panel.press(5)
    wait_until(lambda: ("ok", 5) in panel.feedback)
    assert rec.calls == [("TSBTN129", True), ("TSBTN129", False)]


def test_a_new_boot_id_on_reconnect_is_a_panel_restart(rig):
    p, panel = rig()
    assert accepted(p, panel)
    panel.reboot(boot_id=5678, reset="panic")
    wait_until(lambda: p.thread.boot_id == 5678)
    assert p.thread.counters["restarts"] == 1
    assert accepted(p, panel, 2)


def test_a_restart_behind_an_open_port_is_caught_by_get_info(rig):
    p, panel = rig(config={"identify_interval": 0.3})
    assert accepted(p, panel)
    panel.reboot(boot_id=42, replug=False)
    wait_until(lambda: p.thread.boot_id == 42)
    assert p.thread.counters["restarts"] == 1
    assert p.thread.counters["connects"] == 1
    assert accepted(p, panel, 2)  # the page went again: the panel had reverted


def test_a_panel_that_stops_answering_is_reconnected(rig):
    p, panel = rig(config={"identify_interval": 0.3})
    assert accepted(p, panel)
    panel.silent = True
    wait_until(lambda: "stopped answering" in p.thread.last_error, timeout=4)
    panel.silent = False
    wait_until(
        lambda: p.thread.counters["connects"] >= 2 and p.thread.connected, timeout=4
    )


def test_a_replugged_panel_that_ignores_the_first_handshakes_is_recovered(
    rig, database
):
    # TESSRC1 (AER-8134): the panel reset on USB and the plugin never got a
    # handshake again.  Here the replugged panel leaves three get_info
    # unanswered, then answers; the plugin keeps asking and comes back.
    rec = Recorder()
    database.callback_add("test", "TSBTN129", rec, None)
    p, panel = rig()
    assert accepted(p, panel)
    panel.unplug()
    panel.ignore_get_info = 3
    panel.reboot(boot_id=99, replug=False)
    panel.plug()
    wait_until(lambda: p.thread.counters["connects"] == 2 and p.thread.connected)
    assert p.thread.counters["failed_handshakes"] == 3
    assert p.get_status()["Failed Handshakes"] == 3
    assert p.thread.counters["refused"] == 0
    assert p.thread.counters["restarts"] == 1
    assert accepted(p, panel, 2)
    panel.press(5)
    wait_until(lambda: ("ok", 5) in panel.feedback)
    assert rec.calls == [("TSBTN129", True), ("TSBTN129", False)]


def test_get_info_is_asked_again_within_one_handshake(rig, monkeypatch):
    # panel_serial.py: a request sent while the panel boots is lost, so ask
    # again every second rather than wait out the handshake on one.
    monkeypatch.setattr(tessera.MainThread, "ask_again_seconds", 0.1)
    p, panel = rig(ignore_get_info=2)
    assert accepted(p, panel)
    assert p.thread.counters["failed_handshakes"] == 0
    assert len(panel.lines('{"cmd":"get_info"}')) == 3


def test_a_silent_handshake_reports_what_the_port_printed(rig):
    p, panel = rig()
    assert accepted(p, panel)
    panel.silent = True
    panel.unplug()
    panel.plug()

    def printed():
        # Sent again each poll: a line ahead of the handshake is discarded.
        panel.send("ESP-ROM:esp32p4-eco2-20240710")
        return "it printed: ESP-ROM" in p.thread.last_error

    wait_until(printed)
    assert "did not identify" in p.thread.last_error


def test_a_panel_that_stays_away_is_logged_again_while_it_is_down(
    rig, monkeypatch, caplog
):
    monkeypatch.setattr(tessera.MainThread, "down_log_interval", 0.3)
    p, panel = rig()
    assert accepted(p, panel)
    panel.silent = True
    panel.unplug()
    panel.plug()
    wait_until(
        lambda: sum("not connected for" in r.getMessage() for r in caplog.records)
        >= 2
    )
    assert not p.thread.connected
    silent = [r for r in caplog.records if "did not identify" in r.getMessage()]
    assert [r.levelno for r in silent][:1] == [logging.WARNING]
    assert p.thread.counters["failed_handshakes"] >= 2


def test_the_port_is_opened_with_a_write_timeout(monkeypatch):
    # A write the panel never takes must fail the session, not hold the
    # thread: pyserial blocks forever without write_timeout.
    opened = {}

    def fake_serial(path, **kwargs):
        opened.update(kwargs, path=path)
        return object()

    monkeypatch.setattr(tessera.serial, "Serial", fake_serial)
    tessera.SerialLink.open("/dev/tessera")
    assert opened["write_timeout"] == protocol.WRITE_TIMEOUT > 0


def test_a_write_timeout_is_a_link_error():
    class StuckPort:
        def write(self, raw):
            raise tessera.serial.SerialTimeoutException("Write timeout")

    with pytest.raises(tessera.LinkError, match="write failed"):
        tessera.SerialLink(StuckPort()).send(protocol.GET_INFO)


# -- the page file -------------------------------------------------------------


def test_shipped_page_names_only_keys_in_the_database(database):
    page = Page.load(SPIKE_PAGE)
    for key in page.named_keys():
        database.get_raw_item(key)
    for key in page.pulsed_keys():
        assert database.get_raw_item(key).typestring == "bool"
    assert set(page.shown_keys()) == {"BARO", "HEADBUG", "COURSE", "NAVSRC", "MAPRANGE"}


def test_plugin_refuses_a_page_naming_a_missing_key(database, tmp_path):
    path = tmp_path / "page.yaml"
    path.write_text(
        yaml.safe_dump({"keys": [{"id": 1, "label": "X", "show": "NOSUCHKEY"}]})
    )
    with pytest.raises(plugin_base.PluginFail):
        tessera.Plugin("tessera", {"port": "/dev/null", "page": str(path)}, {})


def test_plugin_refuses_a_pulse_on_a_non_bool_key(database, tmp_path):
    path = tmp_path / "page.yaml"
    path.write_text(
        yaml.safe_dump(
            {"keys": [{"id": 1, "label": "X", "press": {"pulse": "HEADBUG"}}]}
        )
    )
    with pytest.raises(plugin_base.PluginFail):
        tessera.Plugin("tessera", {"port": "/dev/null", "page": str(path)}, {})


def test_page_path_is_relative_to_the_config_directory(database):
    p = tessera.Plugin(
        "tessera",
        {"port": "/dev/null", "CONFIGPATH": os.path.abspath("src/fixgw/config")},
        {},
    )
    assert p.pages[0].named_keys() == Page.load(
        "src/fixgw/config/tessera/xpdr.yaml"
    ).named_keys()


@pytest.mark.parametrize(
    "keys",
    [
        [{"id": 0, "label": "X"}],
        [{"id": 19, "label": "X"}],
        [{"id": 1, "label": ""}],
        [{"id": 1, "label": "X" * 25}],
        [{"id": 1, "label": "X"}, {"id": 1, "label": "Y"}],
        [{"id": 1, "label": "X", "show": "BARO", "text": "Y"}],
        [{"id": 1, "label": "X", "press": {"pulse": "A", "set": "B"}}],
        [{"id": 1, "label": "X", "icon": "gear"}],
        [{"id": 1, "label": "X", "icon": "settings", "show": "BARO"}],
        [{"id": 1, "label": "X", "icon": "settings", "text": "Y"}],
        [{"id": 1, "label": "X", "enum": {0: "A"}}],
        [{"id": 1, "label": "X", "show": "BARO", "enum": {"0": "A"}}],
        [{"id": 1, "label": "X", "show": "BARO", "enum": {0: 1}}],
        [{"id": 1, "label": "X", "show": "BARO", "enum": {}}],
    ],
    ids=[
        "id-0",
        "id-19",
        "empty-label",
        "long-label",
        "duplicate",
        "show-and-text",
        "two-actions",
        "unknown-icon",
        "icon-and-show",
        "icon-and-text",
        "enum-without-show",
        "enum-string-value",
        "enum-number-text",
        "enum-empty",
    ],
)
def test_page_file_errors(keys):
    with pytest.raises(PageError):
        Page({"keys": keys})


# -- the rail and several pages (TESS3, AER-6960) ------------------------------


TWO_PAGES = [(SPIKE_PAGE, None), (SHIPPED_MAP, MAP_ICON)]


def ids(panel):
    return [k["id"] for k in panel.layout]


def railed(p, panel):
    return wait_until(lambda: p.thread.rail_ok and panel.rail)


def test_rail_has_a_button_per_page_and_none_of_the_pc_screens(rig):
    """The rail is the host's: with no AD_RAIL the panel draws keys, agents,
    mixer and status, PC-host screens that mean nothing in an aircraft."""
    p, panel = rig(pages=TWO_PAGES)
    assert accepted(p, panel) and railed(p, panel)
    assert panel.rail == [
        {"k": "keys"},
        {"k": "page", "p": "FIXGW", "g": "MAP", "i": MAP_ICON},
    ]
    assert [e["k"] for e in panel.drawn_rail()] == ["keys", "page"]
    # Sent before the page, with the keys screen brought to the front.
    first_rail = panel.lines("AD_RAIL ")[0][0]
    assert first_rail < panel.lines("AD_CFG_BEGIN")[0][0]
    assert panel.lines("AD_VIEW keys") and panel.view == "keys"
    # The header names the first page, and the rail lights its keys button.
    assert panel.context == {"profile": "FIXGW", "page": "SPIKE"}
    assert panel.lit_rail() == 0
    assert p.get_status()["Page"] == "SPIKE"


def test_one_page_still_replaces_the_default_rail(rig):
    """The older single `page` option is a list of one: the rail is the keys
    button alone, not the four PC screens."""
    p, panel = rig()
    assert accepted(p, panel) and railed(p, panel)
    assert panel.rail == [{"k": "keys"}]
    assert panel.drawn_rail() == [{"k": "keys"}]


def test_a_rail_tap_shows_that_page(rig):
    p, panel = rig(pages=TWO_PAGES)
    assert accepted(p, panel) and railed(p, panel)
    assert ids(panel) == list(range(1, 13)) + [18]
    assert panel.tap_rail(1)
    wait_until(lambda: ids(panel) == MAP_IDS)
    assert accepted(p, panel, 2)
    assert panel.context["page"] == "MAP" and panel.lit_rail() == 1
    assert p.get_status()["Page"] == "MAP"
    # The keys button, with the keys showing, goes back to the first page.
    assert panel.tap_rail(0)
    wait_until(lambda: ids(panel) == list(range(1, 13)) + [18])
    wait_until(lambda: panel.context["page"] == "SPIKE")
    assert panel.lit_rail() == 0


def test_a_swipe_right_goes_back_to_the_first_page(rig):
    p, panel = rig(pages=TWO_PAGES)
    assert accepted(p, panel) and railed(p, panel)
    panel.tap_rail(1)
    wait_until(lambda: ids(panel) == MAP_IDS)
    assert panel.swipe_right()
    wait_until(lambda: ids(panel) == list(range(1, 13)) + [18])


def test_a_press_runs_the_key_of_the_page_shown(rig, database):
    """Key 2 is BARO - on the first page and RANGE - on the map page."""
    baro, rng = Recorder(), Recorder()
    database.callback_add("test", "TSBTN11", baro, None)
    database.callback_add("test", "TSBTN137", rng, None)
    p, panel = rig(pages=TWO_PAGES)
    assert accepted(p, panel) and railed(p, panel)
    panel.tap_rail(1)
    assert accepted(p, panel, 2)
    panel.press(2)
    wait_until(lambda: ("ok", 2) in panel.feedback)
    assert rng.calls == [("TSBTN137", True), ("TSBTN137", False)]
    assert baro.calls == []


def test_a_press_before_the_new_page_is_accepted_runs_the_page_still_shown(
    rig, database
):
    """Until the panel accepts the map page it still shows the first page,
    and a press's id names a key there.  The new page's action never runs
    for it."""
    baro, rng = Recorder(), Recorder()
    database.callback_add("test", "TSBTN11", baro, None)
    database.callback_add("test", "TSBTN137", rng, None)
    p, panel = rig(pages=TWO_PAGES)
    assert accepted(p, panel) and railed(p, panel)
    panel.ignore_cfg_end = 99
    panel.tap_rail(1)
    wait_until(lambda: len(panel.lines("AD_CFG_END")) == 2)
    assert ids(panel) == list(range(1, 13)) + [18]
    panel.press(2)
    wait_until(lambda: ("ok", 2) in panel.feedback)
    assert baro.calls == [("TSBTN11", True), ("TSBTN11", False)]
    assert rng.calls == []


@pytest.mark.parametrize(
    "index, focus", [(1, "TSBTN139"), (0, "TSBTN136")], ids=["map", "first"]
)
def test_a_rail_tap_gives_the_knob_to_the_page(rig, database, index, focus):
    """The page's `focus` is pulsed as a panel key pulses it (AER-6630):
    TSBTN139 is pyEfis's map-range-focus button, TSBTN136 its baro-focus."""
    p, panel = rig(pages=TWO_PAGES)
    assert accepted(p, panel) and railed(p, panel)
    if index == 0:
        panel.tap_rail(1)
        wait_until(lambda: panel.context["page"] == "MAP")
    rec = Recorder()
    database.callback_add("test", focus, rec, None)
    panel.tap_rail(index)
    wait_until(lambda: rec.calls == [(focus, True), (focus, False)])
    # A tap on the page already shown gives the knob back to it.
    panel.tap_rail(index)
    wait_until(lambda: len(rec.calls) == 4)


def test_connecting_moves_no_knob(rig, database):
    """Only a rail tap pulses a page's focus: the panel coming up must not
    take the knob from whatever the pilot gave it to."""
    rec = Recorder()
    database.callback_add("test", "TSBTN136", rec, None)
    p, panel = rig(pages=TWO_PAGES)
    assert accepted(p, panel) and railed(p, panel)
    time.sleep(0.2)  # Behaviour under test: no focus pulse may follow the connect.
    assert rec.calls == []


def test_a_page_without_focus_writes_nothing_on_a_tap(rig, database):
    page = {"name": "PLAIN", "keys": [{"id": 1, "label": "BARO", "show": "BARO"}]}
    p, panel = rig(pages=[(SPIKE_PAGE, None), (page, MAP_ICON)])
    assert accepted(p, panel) and railed(p, panel)
    before = {k: list(v) for k, v in database.writers().items()}
    panel.tap_rail(1)
    wait_until(lambda: ids(panel) == [1])
    assert {k: list(v) for k, v in database.writers().items()} == before


def test_rail_is_sent_again_after_a_restart_and_the_page_kept(rig):
    """The panel keeps no rail through a restart (deck_model.c s_rail)."""
    p, panel = rig(pages=TWO_PAGES, config={"identify_interval": 0.3})
    assert accepted(p, panel) and railed(p, panel)
    panel.tap_rail(1)
    assert accepted(p, panel, 2)
    panel.reboot(boot_id=99, replug=False)
    assert panel.rail == []
    wait_until(lambda: p.thread.boot_id == 99)
    wait_until(lambda: panel.rail and len(panel.lines("AD_RAIL ")) == 2)
    wait_until(lambda: p.thread.counters["rails"] == 2)
    assert p.thread.counters["connects"] == 1
    assert accepted(p, panel, 3)
    assert ids(panel) == MAP_IDS and panel.context["page"] == "MAP"
    assert panel.lit_rail() == 1


def test_rail_is_sent_again_after_a_reconnect_and_the_page_kept(rig):
    p, panel = rig(pages=TWO_PAGES)
    assert accepted(p, panel) and railed(p, panel)
    panel.tap_rail(1)
    assert accepted(p, panel, 2)
    panel.reboot(boot_id=77)
    wait_until(lambda: p.thread.counters["connects"] == 2)
    wait_until(lambda: len(panel.lines("AD_RAIL ")) == 2 and panel.rail)
    assert panel.drawn_rail()[1]["g"] == "MAP"
    assert accepted(p, panel, 3)
    assert ids(panel) == MAP_IDS and panel.context["page"] == "MAP"


def test_a_rail_tap_before_the_panel_accepted_the_rail_is_ignored(rig, database):
    """Until then the panel draws its default rail, where index 0 is its own
    keys button: no page switch and no focus."""
    rec = Recorder()
    database.callback_add("test", "TSBTN136", rec, None)
    p, panel = rig(pages=TWO_PAGES, ignore_rail=True)
    assert accepted(p, panel)
    assert [e["k"] for e in panel.drawn_rail()] == list(VIEWS)
    panel.tap_rail(0)
    wait_until(lambda: p.thread.counters["rail_taps"] == 1)
    time.sleep(0.1)  # Behaviour under test: the tap must switch no page and pulse no focus.
    assert rec.calls == [] and p.thread.current == 0


def test_a_rail_tap_naming_no_page_is_ignored(rig):
    p, panel = rig(pages=TWO_PAGES)
    assert accepted(p, panel) and railed(p, panel)
    panel.send('{"type":"rail","i":5}')
    wait_until(lambda: p.thread.counters["rail_taps"] == 1)
    time.sleep(0.1)  # Behaviour under test: the tap must switch no page.
    assert p.thread.current == 0 and ids(panel) == list(range(1, 13)) + [18]


def test_seven_pages_fill_the_rail_in_one_line():
    pages = [("P%029d" % n, "lc:e%03x" % (0x110 + n)) for n in range(6)]
    line = protocol.rail_line(pages)
    assert len(line.encode()) <= protocol.LINE_MAX
    from .panel import drawn_rail, parse_rail

    rail = parse_rail(line[len("AD_RAIL ") :])
    assert len(rail) == protocol.RAIL_MAX and drawn_rail(rail) == rail


@pytest.mark.parametrize(
    "name, ok",
    [
        ("lc:e110", True),  # map
        ("lc:e0ff", True),  # layout-grid, the keys button's own
        ("lc:e038", True),  # the first glyph
        ("lc:e7b1", True),  # the last
        ("lc:e075", False),  # inside the range, not in the pack
        ("lc:e037", False),
        ("lc:e7b2", False),
        ("lc:E110", False),  # deck_lucide_glyph reads lower case only
        ("map", False),
        ("settings", False),
        (None, False),
    ],
)
def test_rail_icons_are_glyphs_in_the_firmware_pack(name, ok):
    assert protocol.is_lucide(name) is ok


def test_shipped_connection_lists_seven_pages_that_load(database):
    with open(SHIPPED_CONNECTION) as f:
        cfg = yaml.safe_load(f)["tessera"]
    assert "page" not in cfg
    assert [e["file"] for e in cfg["pages"]] == [
        "tessera/xpdr.yaml",
        "tessera/map.yaml",
        "tessera/autopilot.yaml",
        "tessera/flightplan.yaml",
        "tessera/com.yaml",
        "tessera/nav.yaml",
        "tessera/audio.yaml",
    ]
    cfg = dict(cfg, CONFIGPATH=os.path.abspath("src/fixgw/config"))
    cfg.pop("load"), cfg.pop("module")
    p = tessera.Plugin("tessera", cfg, {})
    assert [page.name for page in p.pages] == [
        "XPDR", "MAP", "AUTOPILOT", "FPL", "COM", "NAV", "AUDIO"
    ]
    assert p.icons == [None, MAP_ICON, "lc:e1de", "lc:e53e", "lc:e142", "lc:e09b", "lc:e0f1"]
    assert [page.focus for page in p.pages] == [
        None, "TSBTN139", "TSBTN132", None, "TSBTN151", "TSBTN164", None
    ]
    # The rail is full since NAV (NAVR2); see the rail budget test.
    assert len(p.pages) == protocol.RAIL_MAX
    # The map page writes nothing the old spike page wrote, bar its map
    # toggle buttons' pulses (TESS9; TFC on 162, MAPCTL3; ARSPC on 163,
    # AIRSP5; ORIENT on 166, MAPORIENT1; ND on 167, TESSND1).
    spike = Page.load(SPIKE_PAGE)
    assert set(p.pages[1].written_keys()) - set(spike.written_keys()) == {
        "TSBTN%d" % n for n in list(range(153, 164)) + [166, 167]
    }


def test_shipped_connection_fits_the_rail():
    """The rail budget (TESS6f): the firmware draws at most RAIL_MAX pages and
    stays unchanged, so a new page combines with one already on the rail or
    replaces it.  Every shipped page file is on the rail: one left off is a
    page nobody sees, or a slot someone forgot to give back."""
    with open(SHIPPED_CONNECTION) as f:
        files = [e["file"] for e in yaml.safe_load(f)["tessera"]["pages"]]
    assert len(files) <= protocol.RAIL_MAX
    assert len(set(files)) == len(files)
    shipped = sorted(
        "tessera/" + name
        for name in os.listdir("src/fixgw/config/tessera")
        if name.endswith(".yaml")
    )
    assert sorted(files) == shipped


def test_the_retired_spike_page_still_loads_its_installed_copy(
    database, caplog, tmp_path
):
    # XPDR2: the transponder page took the spike page's first rail slot
    # (Bill, 2026-12-20).  An edited connections/tessera.yaml still names
    # page.yaml, and the seeding left the copy in place: it loads, with a
    # warning naming xpdr.yaml and where the spike page's keys went.
    (tmp_path / "tessera").mkdir()
    with open(SPIKE_PAGE) as f:
        (tmp_path / "tessera" / "page.yaml").write_text(f.read())
    cfg = {
        "port": "/dev/null",
        "pages": [{"file": "tessera/page.yaml"}],
        "CONFIGPATH": str(tmp_path),
    }
    with caplog.at_level(logging.INFO):
        p = tessera.Plugin("tessera", cfg, {})
    assert [page.name for page in p.pages] == ["SPIKE"]
    warned = [
        r.getMessage()
        for r in caplog.records
        if r.levelno == logging.WARNING and "no longer shipped" in r.getMessage()
    ]
    assert len(warned) == 1
    assert "tessera/xpdr.yaml" in warned[0] and "MAP page" in warned[0]


def test_with_no_page_named_the_plugin_shows_the_transponder(database):
    p = tessera.Plugin(
        "tessera",
        {"port": "/dev/null", "CONFIGPATH": os.path.abspath("src/fixgw/config")},
        {},
    )
    assert [page.name for page in p.pages] == ["XPDR"]


def test_a_retired_com_page_still_loads_its_installed_copy(
    database, caplog, tmp_path
):
    # TESS6f: an installed connections/tessera.yaml the user edited still names
    # the page per radio, and the seeding left those copies in place.  They
    # load as they are, with a warning naming com.yaml.
    (tmp_path / "tessera").mkdir()
    with open("src/fixgw/config/tessera/xpdr.yaml") as f:
        (tmp_path / "tessera" / "xpdr.yaml").write_text(f.read())
    for n, name in ((1, "com1.yaml"), (2, "com_2.yaml")):
        (tmp_path / "tessera" / name).write_text(
            yaml.safe_dump(
                {
                    "name": "COM{}".format(n),
                    "keys": [
                        {"id": 1, "label": "ACTIVE", "show": "COMACTFREQ{}".format(n)}
                    ],
                }
            )
        )
    cfg = {
        "port": "/dev/null",
        "pages": [
            {"file": "tessera/xpdr.yaml"},
            {"file": "tessera/com1.yaml", "icon": "lc:e142"},
            {"file": "tessera/com_2.yaml", "icon": "lc:e1fb"},
        ],
        "CONFIGPATH": str(tmp_path),
    }
    with caplog.at_level(logging.INFO):
        p = tessera.Plugin("tessera", cfg, {})
    assert [page.name for page in p.pages] == ["XPDR", "COM1", "COM2"]
    warned = [
        r.getMessage() for r in caplog.records
        if r.levelno == logging.WARNING and "no longer shipped" in r.getMessage()
    ]
    assert len(warned) == 2
    assert warned[0].startswith("Tessera page tessera/com1.yaml is no longer shipped")
    assert "tessera/com.yaml shows both radios" in warned[1]
    pages = [r.getMessage() for r in caplog.records if "Tessera pages:" in r.getMessage()]
    assert len(pages) == 1
    assert "COM2 (" + str(tmp_path / "tessera" / "com_2.yaml") + ")" in pages[0]


def plugin_with(tmp_path, **cfg):
    for n, entry in enumerate(cfg.get("pages", [])):
        if isinstance(entry.get("file"), dict):
            path = tmp_path / ("p%d.yaml" % n)
            path.write_text(yaml.safe_dump(entry["file"]))
            entry["file"] = str(path)
    return tessera.Plugin("tessera", dict({"port": "/dev/null"}, **cfg), {})


@pytest.mark.parametrize(
    "pages",
    [
        [],
        [{"file": SPIKE_PAGE, "icon": MAP_ICON}],
        [{"file": SPIKE_PAGE}, {"file": SHIPPED_MAP}],
        [{"file": SPIKE_PAGE}, {"file": SHIPPED_MAP, "icon": "map"}],
        [{"file": SPIKE_PAGE}, {"file": SHIPPED_MAP, "icon": "lc:e075"}],
        [{"file": SPIKE_PAGE}, {"file": SPIKE_PAGE, "icon": MAP_ICON}],
        [{"file": SPIKE_PAGE}] + [{"file": SHIPPED_MAP, "icon": MAP_ICON}] * 7,
        [{"file": SPIKE_PAGE, "focus": "TSBTN1"}],
        [
            {"file": SPIKE_PAGE},
            {"file": {"name": "X", "focus": "HEADBUG", "keys": []}, "icon": MAP_ICON},
        ],
        [
            {"file": SPIKE_PAGE},
            {"file": {"name": "X", "focus": "NOSUCH", "keys": []}, "icon": MAP_ICON},
        ],
        [
            {"file": SPIKE_PAGE},
            {"file": {"name": "X" * 32, "keys": []}, "icon": MAP_ICON},
        ],
    ],
    ids=[
        "empty",
        "icon-on-the-keys-button",
        "missing-icon",
        "icon-by-name",
        "icon-not-in-pack",
        "duplicate-name",
        "eight-pages",
        "unknown-field",
        "focus-not-bool",
        "focus-missing-key",
        "name-too-long",
    ],
)
def test_page_list_errors(database, tmp_path, pages):
    with pytest.raises(plugin_base.PluginFail):
        plugin_with(tmp_path, pages=[dict(e) for e in pages])


def test_page_and_pages_together_are_refused(database, tmp_path):
    with pytest.raises(plugin_base.PluginFail):
        plugin_with(tmp_path, page=SPIKE_PAGE, pages=[{"file": SPIKE_PAGE}])


# -- question 1: what a full page costs ----------------------------------------


def full_page():
    """18 keys at the firmware's limits: 24-character labels, 7-character values."""
    return Page(
        {
            "keys": [
                {"id": i, "label": "L" * protocol.LABEL_MAX, "show": "BARO"}
                for i in range(1, 19)
            ]
        }
    )


def test_full_page_size_and_wire_time():
    """The numbers doc/plugins/tessera.md quotes.  Through a real 8N1 UART at
    115200 baud the full page takes about 0.15 s to send.  The panel's USB
    Serial/JTAG port ignores the baud rate, so this is an upper bound; TESS2
    measures the real one."""
    read = lambda key: (123.4567, False, False, False, False, False)  # noqa: E731
    payload = protocol.layout_payload(full_page().buttons(read))
    wire = sum(len(line) + 1 for line in protocol.layout_lines(payload))
    assert len(payload) <= protocol.LAYOUT_MAX
    assert 1700 <= wire <= 1850, wire
    assert 0.14 <= protocol.wire_seconds(wire) <= 0.17
