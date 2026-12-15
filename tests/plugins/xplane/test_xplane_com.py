"""X-Plane as the COM radios (TESS6, AER-7228).

The adapter writes each radio's active and standby frequency from the sim,
and sends the pilot's requests (COMACTFREQSETd, COMSTDFREQSETd, COMCMDd) to
the sim.  These tests run it on the real database the default configuration
loads, so every key is read back with its real type, range and tol.  The sim
is a dict of dataref values fed through the same RREF indices the adapter
subscribes.
"""

import struct
from pathlib import Path

import pytest
import yaml

import fixgw.plugin as plugin_base
from fixgw.plugins.xplane import com

# COM1 on 121.500 with 122.800 standby; COM2 on 118.005 with 124.350.
STATE = {
    (1, "act"): 121500.0,
    (1, "std"): 122800.0,
    (2, "act"): 118005.0,
    (2, "std"): 124350.0,
}


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Sim:
    """The adapter, its clock, the packets it sent, and the sim's datarefs."""

    def __init__(self, database, config=None):
        self.db = database
        self.clock = Clock()
        self.sent = []
        self.parent = plugin_base.PluginBase("xplane", {}, {})
        self.com = com.Com(self.parent, self.sent.append, config,
                           clock=self.clock)
        self.state = dict(STATE)
        self.index = {(radio.n, name): i
                      for i, (radio, name) in self.com.refs.items()}

    def reply(self, dt=0.1, **changes):
        """Advance the clock, apply changes (com1_std=...), deliver a reply."""
        self.clock.t += dt
        for name, value in changes.items():
            n, side = name[3], name[5:]
            self.state[(int(n), side)] = value
        for (n, side), value in self.state.items():
            if (n, side) in self.index:
                assert self.com.feed(self.index[(n, side)], value)
        self.com.publish()

    def bus(self, key):
        """(value, old, bad, fail) as the bus reads them."""
        r = self.db.read(key)
        value = round(r[0], 3) if isinstance(r[0], float) else r[0]
        return (value, r[2], r[3], r[4])

    def packets(self):
        """What went to the sim: ("DREF", path, value) or ("CMND", path)."""
        out = []
        for p in self.sent:
            if p.startswith(b"CMND\x00"):
                out.append(("CMND", p[5:].decode()))
            else:
                head, value, path = struct.unpack("<4sxf500s", p)
                assert head == b"DREF"
                out.append(("DREF", path.rstrip(b"\x00").decode(), value))
        return out


@pytest.fixture
def sim(database):
    s = Sim(database)
    yield s
    s.com.close()


def test_both_frequencies_of_both_radios_are_subscribed_once(sim):
    subs = sim.com.subscriptions()
    assert sorted(d for _i, d in subs) == sorted(
        [
            "sim/cockpit2/radios/actuators/com1_frequency_hz_833",
            "sim/cockpit2/radios/actuators/com1_standby_frequency_hz_833",
            "sim/cockpit2/radios/actuators/com2_frequency_hz_833",
            "sim/cockpit2/radios/actuators/com2_standby_frequency_hz_833",
        ]
    )
    assert len({i for i, _d in subs}) == len(subs)
    assert all(i >= com.COM_RREF_BASE for i, _d in subs)


def test_the_rref_ranges_do_not_meet():
    from fixgw.plugins.xplane import adf

    span = len(com.RADIOS) * 2
    assert com.COM_RREF_BASE >= adf.ADF_RREF_BASE + len(adf.DATAREFS)
    assert com.COM_RREF_BASE + span < 5000


def test_the_sims_frequencies_are_the_radios_report(sim):
    sim.reply()
    assert sim.bus("COMACTFREQ1") == (121.5, False, False, False)
    assert sim.bus("COMSTDFREQ1") == (122.8, False, False, False)
    # 8.33 kHz channels keep their third decimal.
    assert sim.bus("COMACTFREQ2") == (118.005, False, False, False)
    assert sim.bus("COMSTDFREQ2") == (124.35, False, False, False)
    assert sim.sent == []  # nothing was asked


def test_an_unnamed_frequency_has_an_empty_name(sim):
    # The database's initial name is "Emergency"; X-Plane names nothing, and
    # a name left from another frequency would be wrong.
    assert sim.bus("COMACTNAME1")[0] == "Emergency"
    sim.reply()
    for key in ("COMACTNAME1", "COMSTDNAME1", "COMACTNAME2", "COMSTDNAME2"):
        assert sim.bus(key)[0] == "", key


def tune_named(sim, khz, name, name_first=False):
    """A pyEfis frequency list entry: COMACTFREQSET1, then COMACTNAMESET1."""
    writes = [("COMACTFREQSET1", khz), ("COMACTNAMESET1", name)]
    for key, value in (writes[::-1] if name_first else writes):
        sim.db.write(key, value)
    sim.com.poll()


def test_an_active_tune_takes_its_name_when_the_sim_shows_it(sim):
    sim.reply()
    tune_named(sim, 134750, "Akron-Canton Tower")
    sim.reply()  # the sim has not followed yet: no name on 121.500
    assert sim.bus("COMACTNAME1")[0] == ""
    sim.reply(com1_act=134750.0)
    assert sim.bus("COMACTFREQ1")[0] == 134.75
    assert sim.bus("COMACTNAME1")[0] == "Akron-Canton Tower"


def test_the_name_may_be_written_before_the_frequency(sim):
    sim.reply()
    tune_named(sim, 134750, "Akron-Canton Tower", name_first=True)
    sim.reply(com1_act=134750.0)
    assert sim.bus("COMACTNAME1")[0] == "Akron-Canton Tower"


def test_a_name_written_long_before_does_not_name_a_tune(sim):
    sim.reply()
    sim.db.write("COMACTNAMESET1", "Old Name")
    sim.com.poll()
    sim.clock.t += com.NAME_PAIR_S + 0.5
    sim.db.write("COMACTFREQSET1", 134750)
    sim.com.poll()
    sim.reply(com1_act=134750.0)
    assert sim.bus("COMACTNAME1")[0] == ""


def test_the_name_moves_with_its_frequency_on_a_swap(sim):
    sim.reply()
    tune_named(sim, 134750, "Akron-Canton Tower")
    sim.reply(com1_act=134750.0)
    sim.db.write("COMCMD1", "1 SWAP")
    sim.com.poll()
    sim.reply(com1_act=122800.0, com1_std=134750.0)  # the sim swapped
    assert sim.bus("COMSTDNAME1")[0] == "Akron-Canton Tower"
    assert sim.bus("COMACTNAME1")[0] == ""


def test_a_name_goes_when_its_frequency_is_retuned_another_way(sim):
    sim.reply()
    tune_named(sim, 134750, "Akron-Canton Tower")
    sim.reply(com1_act=134750.0)
    sim.reply(com1_act=127850.0)  # X-Plane's own knob
    assert sim.bus("COMACTNAME1")[0] == ""
    sim.reply(com1_act=134750.0)  # back again: still that tune's name
    assert sim.bus("COMACTNAME1")[0] == "Akron-Canton Tower"


def test_a_request_outside_the_band_is_refused(sim):
    # pyEfis's ohio.yaml has 12050, and 122.900 stored as 122 in the int key.
    for key, value in (("COMACTFREQSET1", 12050), ("COMACTFREQSET1", 122),
                       ("COMSTDFREQSET1", 117975), ("COMSTDFREQSET1", 137025)):
        sim.db.write(key, value)
    sim.com.poll()
    assert sim.sent == []
    for key, value in (("COMACTFREQSET1", 118000), ("COMSTDFREQSET1", 137000)):
        sim.db.write(key, value)
    sim.com.poll()
    assert [p[2] for p in sim.packets()] == [118000.0, 137000.0]


def test_a_refused_tune_does_not_take_the_name(sim):
    sim.reply()
    tune_named(sim, 12050, "Bad Entry")
    sim.reply()
    assert sim.bus("COMACTNAME1")[0] == ""


def test_a_frequency_follows_the_sim(sim):
    sim.reply()
    sim.reply(com1_std=127850.0)
    assert sim.bus("COMSTDFREQ1")[0] == 127.85
    sim.reply(com1_act=127850.0, com1_std=121500.0)  # the sim swapped
    assert sim.bus("COMACTFREQ1")[0] == 127.85
    assert sim.bus("COMSTDFREQ1")[0] == 121.5


def test_nothing_is_written_until_both_datarefs_are_heard(sim):
    sim.clock.t += 0.1
    sim.com.feed(sim.index[(1, "act")], 125000.0)
    sim.com.publish()
    assert sim.bus("COMACTFREQ1")[0] == 121.5  # the database's initial


def test_a_silent_sim_writes_nothing_and_the_keys_go_old(sim):
    sim.reply()
    sim.clock.t += com.FRESH_S + 0.1
    sim.com.publish()
    item = sim.db.get_raw_item("COMACTFREQ1")
    stamp = item.timestamp
    sim.com.publish()
    assert item.timestamp == stamp


def test_a_frequency_out_of_the_band_is_failed_not_clamped(sim):
    sim.reply(com1_std=0.0)
    assert sim.bus("COMSTDFREQ1")[3] is True
    sim.reply(com1_std=122800.0)
    assert sim.bus("COMSTDFREQ1") == (122.8, False, False, False)


def test_standby_set_tunes_the_sims_standby(sim):
    sim.reply()
    sim.db.write("COMSTDFREQSET1", 127850)
    assert sim.sent == []  # queued: the plugin loop sends it
    sim.com.poll()
    assert sim.packets() == [
        ("DREF", "sim/cockpit2/radios/actuators/com1_standby_frequency_hz_833",
         127850.0)
    ]
    # The bus shows the radio's frequency, not the request, until the sim
    # reports it.
    assert sim.bus("COMSTDFREQ1")[0] == 122.8
    sim.reply(com1_std=127850.0)
    assert sim.bus("COMSTDFREQ1")[0] == 127.85


def test_the_same_frequency_asked_twice_is_sent_twice(sim):
    # Turned away and back to the same channel, or asked again after the sim
    # refused: each write is a request, though the two land in two passes.
    for _ in range(2):
        sim.db.write("COMSTDFREQSET1", 127850)
        sim.com.poll()
    assert len(sim.packets()) == 2


STD1 = "sim/cockpit2/radios/actuators/com1_standby_frequency_hz_833"
STD2 = "sim/cockpit2/radios/actuators/com2_standby_frequency_hz_833"
FLIP1 = ("CMND", "sim/radios/com1_standy_flip")


def test_a_fast_spin_sends_only_the_last_frequency(sim):
    # 40 detents between two passes of the plugin loop: the sim gets the one
    # the knob stopped on, not a backlog it would replay for seconds.
    for n in range(40):
        sim.db.write("COMSTDFREQSET1", 122800 + 25 * (n + 1))
    sim.com.poll()
    assert sim.packets() == [("DREF", STD1, 123800.0)]


def test_tunes_are_never_merged_across_a_swap(sim):
    # Tune A (twice), swap, tune B: the newest tune before the swap, then the
    # swap, then B.  Merging A into B would swap the wrong frequency active.
    sim.db.write("COMSTDFREQSET1", 119000)
    sim.db.write("COMSTDFREQSET1", 119100)
    sim.db.write("COMCMD1", "1 SWAP")
    sim.db.write("COMSTDFREQSET1", 120000)
    sim.db.write("COMSTDFREQSET1", 120500)
    sim.com.poll()
    assert sim.packets() == [
        ("DREF", STD1, 119100.0),
        FLIP1,
        ("DREF", STD1, 120500.0),
    ]


def test_coalescing_is_per_radio(sim):
    # COM2's swap does not split COM1's tunes, and COM1's tune does not
    # supersede COM2's.
    sim.db.write("COMSTDFREQSET1", 119000)
    sim.db.write("COMSTDFREQSET2", 121000)
    sim.db.write("COMCMD2", "1 SWAP")
    sim.db.write("COMSTDFREQSET1", 119500)
    sim.com.poll()
    assert sim.packets() == [
        ("DREF", STD2, 121000.0),
        ("CMND", "sim/radios/com2_standy_flip"),
        ("DREF", STD1, 119500.0),
    ]


def test_every_swap_is_sent(sim):
    for seq in range(1, 4):
        sim.db.write("COMSTDFREQSET1", 119000 + seq)
        sim.db.write("COMCMD1", "%d SWAP" % seq)
    sim.com.poll()
    assert [p for p in sim.packets() if p[0] == "CMND"] == [FLIP1] * 3
    assert len(sim.packets()) == 6


def test_zero_is_ignored(sim):
    sim.db.write("COMSTDFREQSET1", 0)
    sim.db.write("COMACTFREQSET1", 0)
    sim.com.poll()
    assert sim.sent == []


def test_active_set_tunes_the_sims_active(sim):
    sim.db.write("COMACTFREQSET2", 121900)
    sim.com.poll()
    assert sim.packets() == [
        ("DREF", "sim/cockpit2/radios/actuators/com2_frequency_hz_833",
         121900.0)
    ]


def test_a_swap_command_is_one_flip_flop_command(sim):
    sim.db.write("COMCMD1", "7 SWAP")
    sim.com.poll()
    assert sim.packets() == [("CMND", "sim/radios/com1_standy_flip")]


def test_a_flag_change_does_not_send_the_swap_again(sim):
    # Net-FIX's flag sentence sets bad on and off on the item; the database
    # fires the callbacks for each, with the same "1 SWAP".  SWAP is a
    # toggle, so a replay unswaps the radio (CMDREPLAY1, AER-7728).
    sim.db.write("COMCMD1", "1 SWAP")
    item = sim.db.get_raw_item("COMCMD1")
    item.bad = True
    item.bad = False
    sim.com.poll()
    assert sim.packets() == [("CMND", "sim/radios/com1_standy_flip")]


def test_a_flag_change_does_not_send_the_tune_again(sim):
    # A replayed standby tune after a swap would put the requested frequency
    # back on standby, over the one the swap moved there.
    sim.reply()
    sim.db.write("COMSTDFREQSET1", 119100)
    sim.db.write("COMCMD1", "1 SWAP")
    sim.com.poll()
    item = sim.db.get_raw_item("COMSTDFREQSET1")
    item.bad = True
    item.bad = False
    sim.com.poll()
    assert [p[0] for p in sim.packets()] == ["DREF", "CMND"]


def test_two_quick_swaps_are_two_commands(sim):
    for seq in (1, 2):
        sim.db.write("COMCMD2", "%d SWAP" % seq)
    sim.com.poll()
    assert sim.packets() == [("CMND", "sim/radios/com2_standy_flip")] * 2


def test_the_verb_is_read_in_any_case(sim):
    sim.db.write("COMCMD1", "3 swap")
    sim.com.poll()
    assert sim.packets() == [("CMND", "sim/radios/com1_standy_flip")]


def test_an_unknown_or_malformed_command_is_refused_and_logged(sim, caplog):
    for line in ("4 ACTIVE 121500", "SWAP", "x SWAP", "5", ""):
        sim.db.write("COMCMD1", line)
    with caplog.at_level("WARNING"):
        sim.com.poll()
    assert sim.sent == []
    refused = [r for r in caplog.records
               if r.levelname == "WARNING" and "refused" in r.getMessage()]
    # The empty line is no command at all; the other four are refused.
    assert len(refused) == 4


def test_requests_go_in_the_order_written(sim):
    sim.db.write("COMSTDFREQSET1", 119100)
    sim.db.write("COMCMD1", "1 SWAP")
    sim.com.poll()
    kinds = [p[0] for p in sim.packets()]
    assert kinds == ["DREF", "CMND"]


def test_frequency_scale(database):
    s = Sim(database, {"frequency_scale": 10.0})
    try:
        s.reply(com1_act=12150.0, com1_std=12280.0)
        assert s.bus("COMACTFREQ1")[0] == 121.5
        s.db.write("COMSTDFREQSET1", 127850)
        s.com.poll()
        assert s.packets()[0][2] == 12785.0
    finally:
        s.com.close()


def test_radios_option_keeps_one_radio(database):
    s = Sim(database, {"radios": [1]})
    try:
        assert {r.n for r in s.com.radios} == {1}
        s.db.write("COMCMD2", "1 SWAP")
        s.com.poll()
        assert s.sent == []
    finally:
        s.com.close()


def test_close_removes_the_request_callbacks(sim):
    sim.com.close()
    sim.db.write("COMCMD1", "1 SWAP")
    sim.com.poll()
    assert sim.sent == []


def test_shipped_config_enables_the_adapter():
    cfg = yaml.safe_load(
        Path("src/fixgw/config/connections/xplane.yaml").read_text())
    assert cfg["xplane"]["com"]["enabled"] is True
