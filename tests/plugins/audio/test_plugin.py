"""The audio plugin through the gateway's database (AUD1, AER-7360).

The shipped database (h = 4), the real plugin and its worker thread, and a
state file under tmp_path.  Requests go in as AUDCMD writes, the way netfix
or the Tessera plugin writes them; the results are read off the bus."""

import json
import logging
import threading
import time

import pytest

import fixgw.plugins.audio as audio
from tests.waiting import wait_until


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make(tmp_path, mixer="none", clock=None, **extra):
    config = {"mixer": mixer, "state_file": str(tmp_path / "audio_state.json")}
    config.update(extra)
    kwargs = {"clock": clock} if clock is not None else {}
    return audio.Plugin("audio", config, {}, **kwargs)


@pytest.fixture
def started(database, tmp_path):
    p = make(tmp_path)
    p.start()
    yield p
    p.shutdown()


def bus(database, key):
    return database.read(key)[0]


def request(database, p, line):
    """Write one request and wait for the worker to take it."""
    seq = p.panel.seq
    applied = threading.Event()
    real = p.handle

    def handle(got):
        try:
            return real(got)
        finally:
            if got == line:
                applied.set()
    p.handle = handle
    try:
        database.write("AUDCMD", line)
        assert applied.wait(3.0), line
    finally:
        p.handle = real
    return p.panel.seq - seq


# ---- start --------------------------------------------------------------

def test_first_boot_writes_the_defaults_then_audseq(database, started, tmp_path):
    assert [bus(database, "AUD%dMIC" % s) for s in (1, 2, 3, 4)] == [1, 1, 0, 0]
    assert [bus(database, "AUD%dMKR" % s) for s in (1, 2, 3, 4)] == [True, True, False, False]
    assert [bus(database, "AUD%dALRT" % s) for s in (1, 2, 3, 4)] == [True, True, False, False]
    assert [bus(database, "AUD%dGRP" % s) for s in (1, 2, 3, 4)] == [1, 1, 1, 1]
    assert bus(database, "AUDMODE") == 3 and bus(database, "AUDSQL") == 3
    assert bus(database, "AUDSEQ") == 1
    saved = json.loads((tmp_path / "audio_state.json").read_text())
    assert saved["seq"] == 1 and saved["stations"]["1"]["MIC"] == 1
    assert started.is_running()


def test_audpath_is_none_without_a_mixer(database, started):
    wait_until(lambda: started.path is not None)
    assert bus(database, "AUDPATH") == audio.PATH_NONE


@pytest.mark.parametrize("why,config,h", [
    ("mixer", {"mixer": "speaker"}, 4),
    ("h", {}, 9),
    ("h", {}, 0),
    ("h", {}, None),
])
def test_it_refuses_to_start_outside_its_configuration(database, tmp_path, why, config, h, monkeypatch):
    if h is None:
        monkeypatch.delitem(database.variables, "h")
    else:
        monkeypatch.setitem(database.variables, "h", h)
    p = make(tmp_path, **config)
    with pytest.raises(audio.plugin.PluginFail, match=why):
        p.start()
    assert not (tmp_path / "audio_state.json").exists()


def test_it_refuses_to_start_without_its_keys(database, tmp_path, monkeypatch):
    monkeypatch.setitem(database.variables, "h", 6)   # AUD5* and AUD6* do not exist
    with pytest.raises(audio.plugin.PluginFail, match="AUD5MIC"):
        make(tmp_path).start()


# ---- requests -----------------------------------------------------------

def test_a_request_writes_its_state_then_audseq(database, started):
    seen = []
    # AUDSEQ is the staging key: when it moves, the block is already there.
    database.callback_add("t", "AUDSEQ",
                          lambda k, v, u: seen.append((v[0], bus(database, "AUD2MIC"),
                                                       bus(database, "AUD2COM2"))), None)
    assert request(database, started, "18 MIC 2 2") == 1
    assert seen == [(2, 2, True)]
    assert "AUD2RX" not in database.listkeys()          # retired by AUD0d


def test_each_verb_reaches_the_bus(database, started):
    for line, key, value in [
        ("1 MODE CREW", "AUDMODE", 2),
        ("2 LISTEN 4 COM1 ON", "AUD4COM1", True),
        ("3 LISTEN 1 NAV1 ON", "AUD1NAV1", True),
        ("4 ISO 3 ON", "AUD3GRP", 0),
        ("5 VOL 1 -20", "AUD1VOL", -20),
        ("6 VOLSTEP 1 +2", "AUD1VOL", -18),
        ("7 ALRTV 2 6", "AUD2ALRTV", 6),
        ("8 ALRTSTEP 2 -2", "AUD2ALRTV", 4),
        ("9 SQL 4", "AUDSQL", 4),
        ("10 SQLSTEP +1", "AUDSQL", 5),
        ("11 MIC 1 2", "AUD1MIC", 2),
    ]:
        assert request(database, started, line) == 1, line
        assert bus(database, key) == value, line
    assert bus(database, "AUDSEQ") == 12
    assert bus(database, "AUD4GRP") == 2 and bus(database, "AUD3ISO") is True


def test_the_state_file_follows_every_change(database, started, tmp_path):
    request(database, started, "1 LISTEN 3 ADF1 ON")
    saved = json.loads((tmp_path / "audio_state.json").read_text())
    assert saved["stations"]["3"]["ADF1"] is True and saved["seq"] == 2


def test_a_refused_request_changes_nothing_and_is_logged_once(database, started, caplog):
    before = {k: database.read(k)[0] for k in database.listkeys() if k.startswith("AUD") and k != "AUDCMD"}
    with caplog.at_level(logging.DEBUG, logger="fixgw.audio"):
        for line in ("1 LISTEN 1 COM1 OFF", "2 LISTEN 1 COM1 OFF", "3 LISTEN 2 ALRT OFF",
                     "4 MIC 3 1", "5 VOL 1 -41", "6 FLIP 1", "7 LISTEN 9 COM1 ON"):
            assert request(database, started, line) == 0, line
    after = {k: database.read(k)[0] for k in database.listkeys() if k.startswith("AUD") and k != "AUDCMD"}
    assert after == before
    warnings = [r.getMessage() for r in caplog.records
                if r.levelno == logging.WARNING and r.name == "fixgw.audio"]
    assert len(warnings) == 6                           # the I1 refusal once, not twice
    assert sum("I1" in w for w in warnings) == 1


def test_a_request_that_changes_nothing_moves_nothing(database, started):
    # At first boot COM2 is off, and ALL's preset turns it on (AUD0d), so
    # the first ALL is a change and the second is not.
    assert request(database, started, "1 MODE ALL") == 1
    assert request(database, started, "2 MODE ALL") == 0
    assert bus(database, "AUDSEQ") == 2


def test_the_same_text_twice_is_two_requests(database, started):
    request(database, started, "5 VOLSTEP 1 +2")
    request(database, started, "5 VOLSTEP 1 +2")
    assert bus(database, "AUD1VOL") == -8 and bus(database, "AUDSEQ") == 3


def test_a_flag_change_on_audcmd_is_not_a_second_request(database, started):
    request(database, started, "5 VOLSTEP 1 +2")
    database.get_raw_item("AUDCMD").bad = True         # fires the callback again
    database.get_raw_item("AUDCMD").bad = False
    request(database, started, "6 MODE ALL")           # a marker, applied after
    assert bus(database, "AUD1VOL") == -10


# ---- two heads at once (ruling 4) ------------------------------------------

def test_two_heads_pressing_the_same_lamp_at_once_agree(database, started):
    # Both heads show NAV2 off at station 3 and send ON at the same moment;
    # one head then turns it off again, and they repeat.  Absolute verbs:
    # however the two writes interleave, the lamp ends on.
    for round_ in range(20):
        go = threading.Barrier(2)

        def press(head):
            go.wait()
            database.write("AUDCMD", "%d LISTEN 3 NAV2 ON" % round_)
        heads = [threading.Thread(target=press, args=(h,)) for h in "AB"]
        for t in heads:
            t.start()
        for t in heads:
            t.join()
        wait_until(lambda: started.requests.empty() and bus(database, "AUD3NAV2") is True)
        request(database, started, "%d LISTEN 3 NAV2 OFF" % round_)
        assert bus(database, "AUD3NAV2") is False


def test_two_heads_on_the_same_seq_are_two_requests(database, started):
    # Two Tessera instances can take the same seq; both requests apply, in
    # the order they arrive.
    request(database, started, "7 VOLSTEP 2 -3")       # head A
    request(database, started, "7 VOLSTEP 2 -3")       # head B, same seq
    request(database, started, "7 LISTEN 4 MKR ON")    # head A
    request(database, started, "7 LISTEN 4 MKR OFF")   # head B, later: wins
    assert bus(database, "AUD2VOL") == -18
    assert bus(database, "AUD4MKR") is False
    assert bus(database, "AUDSEQ") == 5


def test_two_heads_writing_at_once_leave_a_consistent_panel(database, started):
    # Head A works the pilot's side, head B the cabin, concurrently.  Every
    # applied request keeps the invariants, and AUDSEQ counts one per change.
    changes = []
    real = started.handle

    def counting(line):
        changed = real(line)
        changes.append(changed)
        return changed
    started.handle = counting
    a = ["%d LISTEN 1 %s %s" % (i, src, on) for i in range(10)
         for src, on in (("NAV1", "ON"), ("NAV1", "OFF"))]
    b = ["%d ISO 3 %s" % (i, on) for i in range(10) for on in ("ON", "OFF")]
    go = threading.Barrier(2)

    def head(lines):
        go.wait()
        for line in lines:
            database.write("AUDCMD", line)
    heads = [threading.Thread(target=head, args=(x,)) for x in (a, b)]
    for t in heads:
        t.start()
    for t in heads:
        t.join()
    # Drained and quiet.  Normally all 40 requests; the database can lose a
    # write that lands within microseconds of another (doc/plugins/audio.md),
    # so the count is not asserted, only that AUDSEQ counts what applied.
    quiet = {"n": -1, "since": time.monotonic()}

    def settled():
        if len(changes) != quiet["n"]:
            quiet["n"], quiet["since"] = len(changes), time.monotonic()
        return started.requests.empty() and time.monotonic() - quiet["since"] > 0.5
    wait_until(settled)
    started.handle = real
    assert len(changes) >= 39
    assert started.panel.broken() == []
    assert bus(database, "AUDSEQ") == 1 + sum(changes)
    assert bus(database, "AUD1NAV1") is False and bus(database, "AUD3ISO") is False


# ---- restart (6.1) -------------------------------------------------------

def test_a_restart_restores_the_panel_and_moves_audseq_on(database, tmp_path):
    p = make(tmp_path)
    p.start()
    for line in ("1 MODE CREW", "2 MIC 2 2", "3 VOL 1 -35", "4 VOL 3 -38",
                 "5 LISTEN 3 NAV1 ON", "6 ALRTV 1 2"):
        request(database, p, line)
    seq = bus(database, "AUDSEQ")
    p.shutdown()
    # The gateway restarts: a fresh database, the same state file.
    database.init("src/fixgw/config/database.yaml")
    q = make(tmp_path)
    q.start()
    try:
        assert bus(database, "AUDMODE") == 2 and bus(database, "AUD2MIC") == 2
        assert bus(database, "AUD3GRP") == 2 and bus(database, "AUD3NAV1") is True
        assert bus(database, "AUD1ALRTV") == 2
        assert bus(database, "AUD1VOL") == -20      # I4: the crew floor
        assert bus(database, "AUD3VOL") == -38      # a passenger keeps theirs
        assert bus(database, "AUDSEQ") == seq + 1
    finally:
        q.shutdown()


def test_audseq_never_counts_down_when_only_the_plugin_restarts(database, tmp_path):
    p = make(tmp_path)
    p.start()
    p.shutdown()
    (tmp_path / "audio_state.json").unlink()            # the file is lost
    database.write("AUDSEQ", 50)                        # the bus still has 50
    q = make(tmp_path)
    q.start()
    try:
        assert bus(database, "AUDSEQ") == 51
    finally:
        q.shutdown()


def test_an_unreadable_state_file_is_the_first_boot(database, tmp_path, caplog):
    (tmp_path / "audio_state.json").write_text("{not json")
    p = make(tmp_path)
    with caplog.at_level(logging.WARNING, logger="fixgw.audio"):
        p.start()
    try:
        assert bus(database, "AUD1MIC") == 1 and bus(database, "AUDSEQ") == 1
        assert any("could not read" in r.getMessage() for r in caplog.records)
    finally:
        p.shutdown()


# ---- AUDPATH (4.2) ------------------------------------------------------

@pytest.mark.parametrize("mixer,report,ack,seq,lag,want", [
    ("none", (3, False, True), 0, 9, 9.0, audio.PATH_NONE),
    ("xplane", (3, False, True), 5, 5, 9.0, audio.PATH_SIM),
    ("icom1", (1, False, True), 5, 5, 9.0, audio.PATH_DIGITAL),
    ("icom1", (1, False, True), 4, 5, 1.0, audio.PATH_DIGITAL),     # inside 2 s
    ("icom1", (1, False, True), 4, 5, 2.5, audio.PATH_NOT_APPLIED),
    ("xplane", (3, False, True), 0, 5, 2.5, audio.PATH_NOT_APPLIED),
    ("icom1", (2, False, True), 0, 5, 9.0, audio.PATH_ANALOG),
    ("icom1", (1, True, True), 5, 5, 9.0, audio.PATH_UNKNOWN),      # old or flagged
    ("icom1", (0, False, False), 5, 5, 9.0, audio.PATH_UNKNOWN),    # never written
    ("icom1", (0, False, True), 5, 5, 9.0, audio.PATH_UNKNOWN),
])
def test_audio_path(mixer, report, ack, seq, lag, want):
    assert audio.audio_path(mixer, report, ack, seq, lag) == want


def test_audpath_follows_the_mixer_on_the_bus(database, tmp_path):
    clock = Clock()
    p = make(tmp_path, mixer="xplane", clock=clock)
    p.start()
    # Stop the worker and drive its passes by hand, on the fake clock.
    p.stopping.set()
    p.thread.join(2.0)
    p.update_path()
    assert bus(database, "AUDPATH") == audio.PATH_UNKNOWN         # never written
    database.write("AUDMIXER", 3)
    database.write("AUDACK", 1)
    p.update_path()
    assert bus(database, "AUDPATH") == audio.PATH_SIM
    clock.t += 30.0                                               # a long quiet spell
    p.handle("2 LISTEN 1 NAV1 ON")                                # AUDSEQ 2, AUDACK 1
    p.update_path()
    clock.t += 1.0
    p.update_path()
    assert bus(database, "AUDPATH") == audio.PATH_SIM             # behind, inside 2 s
    clock.t += 1.5
    p.update_path()
    assert bus(database, "AUDPATH") == audio.PATH_NOT_APPLIED
    database.write("AUDACK", 2)
    p.update_path()
    assert bus(database, "AUDPATH") == audio.PATH_SIM
    # The mixer departs from a block it confirmed long after the change: the
    # 2 s run from when AUDACK fell behind, not from when AUDSEQ moved.
    clock.t += 30.0
    database.write("AUDACK", 0)
    p.update_path()
    assert bus(database, "AUDPATH") == audio.PATH_SIM
    clock.t += 1.2
    database.write("AUDACK", 2)                                   # undone within 2 s
    p.update_path()
    assert bus(database, "AUDPATH") == audio.PATH_SIM
    database.write("AUDACK", 0)
    p.update_path()
    clock.t += 2.1
    p.update_path()
    assert bus(database, "AUDPATH") == audio.PATH_NOT_APPLIED     # held off: annunciated
    database.write("AUDACK", 2)
    p.update_path()
    assert bus(database, "AUDPATH") == audio.PATH_SIM
    database.write("AUDMIXER", 2)
    p.update_path()
    assert bus(database, "AUDPATH") == audio.PATH_ANALOG
    database.get_raw_item("AUDMIXER").fail = True
    p.update_path()
    assert bus(database, "AUDPATH") == audio.PATH_UNKNOWN
    p.db_callback_del("AUDCMD", p._on_request)


# ---- where the mixer comes from (config-pull, AUD3) ------------------------

@pytest.mark.parametrize("config,prefs,want", [
    ({"mixer": "icom1"}, {"audio_mixer": "xplane"}, ("icom1", "connection")),
    ({"mixer": ""}, {"audio_mixer": "xplane"}, ("xplane", "preferences")),
    ({}, {"audio_mixer": " ICOM1 "}, ("icom1", "preferences")),
    ({"mixer": None}, {}, ("none", "default")),
    ({"mixer": ""}, {"audio_mixer": ""}, ("none", "default")),
])
def test_a_blank_mixer_is_read_from_the_preferences(config, prefs, want):
    assert audio.resolve_mixer(config, prefs) == want


def test_the_preference_reaches_audpath(database, tmp_path, monkeypatch):
    monkeypatch.setattr(audio.plugin, "preferences", {"audio_mixer": "xplane"})
    p = make(tmp_path, mixer="")
    p.start()
    try:
        assert p.mixer == "xplane"
        wait_until(lambda: p.path is not None)
        assert bus(database, "AUDPATH") == audio.PATH_UNKNOWN    # no mixer has answered
    finally:
        p.shutdown()


def test_a_bad_preference_is_refused_like_a_bad_mixer(database, tmp_path, monkeypatch):
    monkeypatch.setattr(audio.plugin, "preferences", {"audio_mixer": "speaker"})
    with pytest.raises(audio.plugin.PluginFail, match="speaker"):
        make(tmp_path, mixer="").start()


def test_a_station_count_from_preferences_reaches_the_plugin(database, tmp_path):
    # AUD3's route: config-pull writes `variables: {h: 2}` in
    # preferences.yaml.custom and the server passes it to database.init
    # (fix-gateway#408); the keys and the panel follow it.
    database.init("src/fixgw/config/database.yaml", overrides={"h": 2})
    assert "AUD2MIC" in database.listkeys() and "AUD3MIC" not in database.listkeys()
    p = make(tmp_path)
    p.start()
    try:
        assert p.panel.h == 2
        assert request(database, p, "1 LISTEN 3 COM1 OFF") == 0     # station 3 does not exist
        assert request(database, p, "2 LISTEN 2 COM1 OFF") == 1
    finally:
        p.shutdown()


# ---- the AUX input (AUD0e, AER-8182) ------------------------------------------

def test_the_aux_verbs_reach_the_bus(database, started):
    assert bus(database, "AUD3AUX") is False and bus(database, "AUD3AUXV") == -12
    assert bus(database, "AUDAUXDUCK") == 12            # the default, no setting
    for line, key, value in [
        ("1 AUX 3 ON", "AUD3AUX", True),
        ("2 AUXV 3 -20", "AUD3AUXV", -20),
        ("3 AUXSTEP 3 +2", "AUD3AUXV", -18),
        ("4 AUX 3 OFF", "AUD3AUX", False),
    ]:
        assert request(database, started, line) == 1, line
        assert bus(database, key) == value, line
    assert request(database, started, "5 AUXV 3 3") == 0          # outside -40 to 0
    assert bus(database, "AUD3AUXV") == -18


def test_aux_survives_a_restart(database, tmp_path):
    p = make(tmp_path)
    p.start()
    try:
        request(database, p, "1 AUX 2 ON")
        request(database, p, "2 AUXV 2 -30")
    finally:
        p.shutdown()
    database.write("AUD2AUX", False)
    database.write("AUD2AUXV", -12)
    q = make(tmp_path)
    q.start()
    try:
        assert bus(database, "AUD2AUX") is True and bus(database, "AUD2AUXV") == -30
    finally:
        q.shutdown()


@pytest.mark.parametrize("config,prefs,want", [
    ({"aux_duck": 15}, {"audio_aux_duck": 10}, (15, "connection")),
    ({"aux_duck": ""}, {"audio_aux_duck": 10}, (10, "preferences")),
    ({}, {"audio_aux_duck": "14"}, ("14", "preferences")),
    ({}, {}, (12, "default")),
    ({"aux_duck": None}, {"audio_aux_duck": " "}, (12, "default")),
])
def test_the_aux_duck_is_read_like_the_mixer(config, prefs, want):
    assert audio.resolve_aux_duck(config, prefs) == want


def test_the_aux_duck_setting_reaches_the_bus_held_to_its_range(database, tmp_path, monkeypatch, caplog):
    # One database for every case (the fixture reloads it per test).
    cases = [
        ({"aux_duck": 15}, {}, 15, None),
        ({}, {"audio_aux_duck": "10"}, 10, None),
        ({"aux_duck": 20}, {}, 15, "outside 10 to 15: 15 dB"),
        ({"aux_duck": 3}, {}, 10, "outside 10 to 15: 10 dB"),
        ({"aux_duck": "deep"}, {}, 12, "not a whole number of dB: 12 dB"),
        ({"aux_duck": 12.5}, {}, 12, "not a whole number of dB: 12 dB"),
        ({"aux_duck": True}, {}, 12, "not a whole number of dB: 12 dB"),
    ]
    for config, prefs, want, logged in cases:
        monkeypatch.setattr(audio.plugin, "preferences", prefs)
        caplog.clear()
        p = make(tmp_path, **config)
        p.start()
        try:
            assert bus(database, "AUDAUXDUCK") == want, config
            warnings = [r.getMessage() for r in caplog.records
                        if r.levelno == logging.WARNING and "aux_duck" in r.getMessage()]
            if logged:
                assert len(warnings) == 1 and logged in warnings[0], (config, warnings)
            else:
                assert warnings == [], config
        finally:
            p.shutdown()


def test_the_aux_duck_is_not_a_pilot_request(database, started):
    assert request(database, started, "1 AUXDUCK 15") == 0
    assert bus(database, "AUDAUXDUCK") == 12
