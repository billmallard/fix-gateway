"""X-Plane as the audio panel's mixer (AUD1, AER-7360).

The adapter sends stations 1 and 2's audio state to X-Plane's pilot and
copilot audio panels when AUDSEQ moves, reads the same datarefs back, and
writes AUDACK when X-Plane holds the block (AUD0 brief section 7.2).  These
tests run it on the real database the default configuration loads; the sim
is a dict of dataref values that takes the adapter's DREFs and answers
through the same RREF indices the adapter subscribes."""

import struct
from pathlib import Path

import pytest
import yaml

import fixgw.plugin as plugin_base
import fixgw.plugins.audio as audio_plugin
from fixgw.plugins.xplane import audio, com

D = "sim/cockpit2/radios/actuators/"
PILOT = {"AUTO": D + "audio_selection_com_auto", "MIC": D + "audio_com_selection",
         "COM1": D + "audio_selection_com1", "COM2": D + "audio_selection_com2",
         "NAV1": D + "audio_selection_nav1", "NAV2": D + "audio_selection_nav2",
         "ADF1": D + "audio_selection_adf1", "MKR": D + "audio_marker_enabled"}
COPILOT = {"AUTO": D + "audio_selection_com_auto_copilot",
           "MIC": D + "audio_com_selection_man_copilot",
           "COM1": D + "audio_selection_com1_copilot", "COM2": D + "audio_selection_com2_copilot",
           "NAV1": D + "audio_selection_nav1_copilot", "NAV2": D + "audio_selection_nav2_copilot",
           "ADF1": D + "audio_selection_adf1_copilot", "MKR": D + "audio_marker_enabled_copilot"}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Sim:
    """The adapter, its clock, the packets it sent, and X-Plane's datarefs.
    X-Plane's panels start with com auto on and only COM1 heard."""

    def __init__(self, database, config=None):
        self.db = database
        self.clock = Clock()
        self.sent = []
        self.parent = plugin_base.PluginBase("xplane", {}, {})
        self.audio = audio.Audio(self.parent, self.sent.append, config, clock=self.clock)
        self.xp = {}
        for panel in (PILOT, COPILOT):
            for field, dref in panel.items():
                self.xp[dref] = {"AUTO": 1, "MIC": 6, "COM1": 1}.get(field, 0)

    def packets(self):
        """[(dataref, value)] sent since the last call."""
        out = []
        for p in self.sent:
            head, value, path = struct.unpack("<4sxf500s", p)
            assert head == b"DREF"
            out.append((path.rstrip(b"\x00").decode(), value))
        self.sent.clear()
        return out

    def step(self, dt=0.1, deliver=True):
        """Advance the clock; X-Plane takes what was sent and answers."""
        self.audio.poll()
        for dref, value in self.packets():
            self.xp[dref] = value
        self.clock.t += dt
        if deliver:
            self.answer()

    def answer(self):
        for index, dref in self.audio.drefs.items():
            assert self.audio.feed(index, self.xp[dref])
        self.audio.publish()

    def bus(self, key):
        return self.db.read(key)[0]


def audio_state(db, seq=1, **station_keys):
    """Write what the audio plugin writes at first boot (and any changes),
    then AUDSEQ."""
    for s in (1, 2, 3, 4):
        crew = s <= 2
        for name, v in (("MIC", 1 if crew else 0), ("COM1", True),
                        ("COM2", False), ("NAV1", False), ("NAV2", False),
                        ("ADF1", False), ("MKR", crew)):
            db.write("AUD%d%s" % (s, name), v)
    for key, v in station_keys.items():
        db.write(key, v)
    db.write("AUDSEQ", seq)


@pytest.fixture
def sim(database):
    return Sim(database)


def test_both_panels_are_subscribed_once(sim):
    subs = sim.audio.subscriptions()
    assert sorted(d for _i, d in subs) == sorted(list(PILOT.values()) + list(COPILOT.values()))
    assert len({i for i, _d in subs}) == len(subs) == 16
    assert all(i >= audio.AUDIO_RREF_BASE for i, _d in subs)


def test_the_rref_ranges_do_not_meet():
    assert audio.AUDIO_RREF_BASE >= com.COM_RREF_BASE + len(com.RADIOS) * 2
    assert audio.AUDIO_RREF_BASE + 16 < 6000


def test_nothing_is_sent_or_written_until_the_audio_plugin_runs(sim):
    for _ in range(30):
        sim.step()
    assert sim.sent == []
    assert not sim.db.get_raw_item("AUDMIXER").written
    assert not sim.db.get_raw_item("AUDACK").written


def test_audseq_sends_the_block_auto_and_mic_first(sim):
    audio_state(sim.db)
    sim.audio.poll()
    sent = sim.packets()
    assert dict(sent) == {
        PILOT["AUTO"]: 0, PILOT["MIC"]: 6, PILOT["COM1"]: 1, PILOT["COM2"]: 0,
        PILOT["NAV1"]: 0, PILOT["NAV2"]: 0, PILOT["ADF1"]: 0, PILOT["MKR"]: 1,
        COPILOT["AUTO"]: 0, COPILOT["MIC"]: 6, COPILOT["COM1"]: 1, COPILOT["COM2"]: 0,
        COPILOT["NAV1"]: 0, COPILOT["NAV2"]: 0, COPILOT["ADF1"]: 0, COPILOT["MKR"]: 1,
    }
    order = [d for d, _v in sent]
    firsts = {PILOT["AUTO"], PILOT["MIC"], COPILOT["AUTO"], COPILOT["MIC"]}
    assert set(order[:4]) == firsts
    assert len(sent) == 16


def test_the_listen_sent_is_the_receiver_key_alone(sim):
    # AUD0d: no AUDhRX over the receivers, so each listen switch is its key.
    audio_state(sim.db, AUD2COM1=False, AUD2NAV1=True, AUD2MKR=False, AUD1NAV2=True)
    sim.audio.poll()
    sent = dict(sim.packets())
    assert sent[COPILOT["COM1"]] == 0 and sent[COPILOT["MKR"]] == 0
    assert sent[COPILOT["NAV1"]] == 1 and sent[PILOT["NAV2"]] == 1


def test_mic_none_is_not_sent(sim):
    audio_state(sim.db, AUD1MIC=0, AUD2MIC=2)
    sim.audio.poll()
    sent = dict(sim.packets())
    assert PILOT["MIC"] not in sent
    assert sent[COPILOT["MIC"]] == 7


def test_audack_follows_audseq_once_xplane_holds_the_block(sim):
    audio_state(sim.db, seq=4)
    sim.step(deliver=False)
    assert not sim.db.get_raw_item("AUDACK").written     # nothing heard yet
    sim.answer()
    assert sim.bus("AUDACK") == 4 and sim.bus("AUDMIXER") == 3
    sim.db.write("AUD2MIC", 2)
    sim.db.write("AUD2COM2", True)
    sim.db.write("AUDSEQ", 5)
    sim.step()
    assert sim.bus("AUDACK") == 5
    assert sim.xp[COPILOT["MIC"]] == 7 and sim.xp[COPILOT["COM2"]] == 1


def test_audack_is_a_read_back_not_an_echo(sim):
    # X-Plane drops the block (the sim is paused, or the dataref is not
    # writable on this aircraft): AUDACK never moves.
    audio_state(sim.db, seq=3, AUD1NAV1=True)
    sim.audio.poll()
    sim.packets()                     # sent, and lost
    sim.clock.t += 0.1
    sim.answer()
    assert not sim.db.get_raw_item("AUDACK").written
    assert sim.bus("AUDMIXER") == 3   # X-Plane still answers


def test_a_reply_from_before_the_block_does_not_ack_it(sim):
    audio_state(sim.db, seq=1)
    sim.step()                        # block 1 sent, held, acked
    assert sim.bus("AUDACK") == 1
    # The state moves back to what X-Plane already shows from before: a
    # reply heard before the new block was sent cannot ack it.
    sim.db.write("AUDSEQ", 2)
    sim.audio.poll()
    sim.audio.publish()               # no new reply yet
    assert sim.bus("AUDACK") == 1
    sim.clock.t += 0.1
    sim.answer()
    assert sim.bus("AUDACK") == 2


def test_a_click_in_the_sim_is_undone_and_logged_once(sim, caplog):
    audio_state(sim.db)
    sim.step()
    assert sim.bus("AUDACK") == 1
    sim.xp[PILOT["COM2"]] = 1         # the bench user clicks COM2 in the cockpit
    sim.clock.t += 0.1
    sim.answer()
    assert sim.bus("AUDACK") == 0     # at once: X-Plane left the confirmed block
    with caplog.at_level("WARNING"):
        sim.clock.t += 0.5
        sim.audio.poll()              # inside SETTLE_S: not yet sent again
        assert sim.packets() == []
        sim.answer()
        sim.clock.t += 0.5
        sim.audio.poll()              # off for SETTLE_S: sent again
        resent = sim.packets()
        sim.clock.t += 0.3
        sim.audio.poll()              # not again within SETTLE_S of that send
        assert sim.packets() == []
    assert resent == [(PILOT["COM2"], 0)]
    sim.xp[PILOT["COM2"]] = 0
    sim.clock.t += 0.1
    sim.answer()
    assert sim.bus("AUDACK") == 1
    warnings = [r for r in caplog.records if "X-Plane holds" in r.getMessage()]
    assert len(warnings) == 1


def test_a_lost_dref_is_sent_again(sim):
    # Before any read-back: a DREF of the block lost on the way.
    audio_state(sim.db, seq=2, AUD1NAV1=True)
    sim.audio.poll()
    sim.packets()                     # all lost
    for _ in range(12):
        sim.clock.t += 0.1
        sim.answer()
        sim.audio.poll()
    assert (PILOT["NAV1"], 1) in sim.packets()
    assert not sim.db.get_raw_item("AUDACK").written


def test_audmixer_only_while_xplane_answers(sim):
    audio_state(sim.db)
    sim.step()
    item = sim.db.get_raw_item("AUDMIXER")
    stamp = item.timestamp
    sim.clock.t += 0.1
    sim.answer()
    assert item.timestamp == stamp    # within MIXER_PERIOD_S: not again
    sim.clock.t += audio.FRESH_S + 0.5
    sim.audio.publish()               # X-Plane silent: nothing written
    assert item.timestamp == stamp


def test_one_station_drives_only_the_pilots_panel(database, monkeypatch):
    monkeypatch.setitem(database.variables, "h", 1)
    s = Sim(database)
    assert sorted(d for _i, d in s.audio.subscriptions()) == sorted(PILOT.values())


def test_the_adapter_is_off_without_its_keys(database, monkeypatch):
    monkeypatch.setitem(database.variables, "h", 0)
    assert Sim(database).audio.enabled is False


def test_shipped_config_ships_it_off_with_the_audio_plugin():
    xp = yaml.safe_load(Path("src/fixgw/config/connections/xplane.yaml").read_text())
    au = yaml.safe_load(Path("src/fixgw/config/connections/audio.yaml").read_text())
    # Off as shipped: no enabled of its own, and no audio_mixer preference.
    assert (xp["xplane"]["audio"] or {}).get("enabled") is None
    assert audio.audio_enabled(xp["xplane"]["audio"], {}) is False
    assert au["audio"]["mixer"] == ""
    assert audio_plugin.resolve_mixer(au["audio"], {}) == ("none", "default")


@pytest.mark.parametrize("config,prefs,want", [
    ({}, {}, False),
    (None, {"audio_mixer": "xplane"}, True),            # config-pull's one line
    ({}, {"audio_mixer": " XPlane "}, True),
    ({}, {"audio_mixer": "icom1"}, False),
    ({"enabled": False}, {"audio_mixer": "xplane"}, False),   # the block wins
    ({"enabled": True}, {"audio_mixer": "none"}, True),
    ({"enabled": "yes"}, {}, False),                    # only true is true
])
def test_the_adapter_follows_audio_mixer_unless_it_says_otherwise(config, prefs, want):
    assert audio.audio_enabled(config, prefs) is want


# ---- with the audio plugin: the bench's round trip, in-process -------------

def test_a_mic_and_a_listen_request_reach_xplane_and_audack_follows(database, tmp_path):
    clock = Clock()
    gw = audio_plugin.Plugin("audio", {"mixer": "xplane",
                                       "state_file": str(tmp_path / "s.json")}, {},
                             clock=clock)
    gw.start()
    gw.stopping.set()                 # drive its passes by hand
    gw.thread.join(2.0)
    try:
        sim = Sim(database)
        sim.step()
        assert sim.bus("AUDACK") == sim.bus("AUDSEQ") == 1
        gw.update_path()
        assert sim.bus("AUDPATH") == audio_plugin.PATH_SIM
        assert gw.handle("2 MIC 2 2")
        assert gw.handle("3 LISTEN 1 NAV1 ON")
        sim.step()
        assert sim.xp[COPILOT["MIC"]] == 7 and sim.xp[COPILOT["COM2"]] == 1
        assert sim.xp[PILOT["NAV1"]] == 1
        assert sim.bus("AUDACK") == sim.bus("AUDSEQ") == 3
        clock.t += 3.0
        gw.update_path()
        assert sim.bus("AUDPATH") == audio_plugin.PATH_SIM
    finally:
        gw.db_callback_del("AUDCMD", gw._on_request)


def test_an_aux_request_is_gateway_only_and_still_acknowledged(database, tmp_path):
    """AUD0e: X-Plane has no AUX input, so an AUX change sends no dataref.
    AUDSEQ still moves, and the adapter acknowledges the unchanged block, so
    AUDPATH stays SIM rather than reading NOT APPLIED."""
    clock = Clock()
    gw = audio_plugin.Plugin("audio", {"mixer": "xplane",
                                       "state_file": str(tmp_path / "s.json")}, {},
                             clock=clock)
    gw.start()
    gw.stopping.set()                 # drive its passes by hand
    gw.thread.join(2.0)
    try:
        sim = Sim(database)
        sim.step()
        before = dict(sim.xp)
        assert gw.handle("2 AUX 1 ON") and gw.handle("3 AUXSTEP 1 -2")
        sim.step()
        assert sim.xp == before
        assert all("aux" not in d.lower() for _i, d in sim.audio.subscriptions())
        assert sim.bus("AUDACK") == sim.bus("AUDSEQ") == 3
        clock.t += 3.0
        gw.update_path()
        assert sim.bus("AUDPATH") == audio_plugin.PATH_SIM
    finally:
        gw.db_callback_del("AUDCMD", gw._on_request)
