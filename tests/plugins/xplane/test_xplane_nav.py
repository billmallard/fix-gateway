"""X-Plane as the NAV radios (NAVR1, AER-7529).

The adapter writes each radio's active and standby frequency and its received
ident from the sim, and sends the pilot's requests (NAVnFREQSET,
NAVnSTDFREQSET, NAVCMDn) to the sim.  These tests run it on the real database
the default configuration loads, so every key is read back with its real
type, range and tol.  The sim is a dict of dataref values fed through the
same RREF indices the adapter subscribes.
"""

import logging
import struct

import pytest

import fixgw.plugin as plugin_base
from fixgw.plugins.xplane import nav

# NAV1 on 110.30 (IBOS) with 113.90 standby; NAV2 on 112.00, no station.
# Frequencies in X-Plane's 10 Hz units.
STATE = {
    (1, "act"): 11030.0,
    (1, "std"): 11390.0,
    (1, "id"): "IBOS",
    (2, "act"): 11200.0,
    (2, "std"): 11720.0,
    (2, "id"): "",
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
        self.nav = nav.Nav(self.parent, self.sent.append, config,
                           clock=self.clock)
        self.state = dict(STATE)
        self.index = {(radio.n, name): i
                      for i, (radio, name) in self.nav.refs.items()}

    def values(self, n):
        """Every dataref of radio n, as X-Plane would report it."""
        out = {"act": self.state[(n, "act")], "std": self.state[(n, "std")]}
        ident = self.state[(n, "id")].encode("ascii")
        for i in range(nav.ID_BYTES):
            out[f"id{i}"] = float(ident[i]) if i < len(ident) else 0.0
        return out

    def reply(self, dt=0.1, **changes):
        """Advance the clock, apply changes (nav1_std=..., nav2_id=...),
        deliver a reply."""
        self.clock.t += dt
        for name, value in changes.items():
            n, side = int(name[3]), name[5:]
            self.state[(n, side)] = value
        for n in (1, 2):
            for name, value in self.values(n).items():
                if (n, name) in self.index:
                    assert self.nav.feed(self.index[(n, name)], value)
        self.nav.publish()

    def swap_in_sim(self, n):
        """What X-Plane does with the flip-flop command."""
        a, s = self.state[(n, "act")], self.state[(n, "std")]
        self.state[(n, "act")], self.state[(n, "std")] = s, a

    def ask(self, key, value):
        """A pilot's request on the bus, sent at the plugin loop's next pass."""
        self.db.write(key, value)
        self.nav.poll()

    def bus(self, key):
        """(value, old, bad, fail) as the bus reads them."""
        r = self.db.read(key)
        value = round(r[0], 2) if isinstance(r[0], float) else r[0]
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
    s.nav.close()


GOOD = (False, False, False)


def test_frequencies_and_ident_bytes_of_both_radios_are_subscribed_once(sim):
    subs = sim.nav.subscriptions()
    paths = sorted(d for _i, d in subs)
    for n in (1, 2):
        assert f"sim/cockpit2/radios/actuators/nav{n}_frequency_hz" in paths
        assert f"sim/cockpit2/radios/actuators/nav{n}_standby_frequency_hz" in paths
        for i in range(nav.ID_BYTES):
            assert f"sim/cockpit2/radios/indicators/nav{n}_nav_id[{i}]" in paths
    assert len(paths) == 2 * (2 + nav.ID_BYTES)
    assert len({i for i, _d in subs}) == len(subs)


def test_the_rref_ranges_do_not_meet():
    from fixgw.plugins.xplane import audio

    assert nav.NAV_RREF_BASE > audio.AUDIO_RREF_BASE + 100
    assert nav.NAV_RREF_BASE + 2 * (2 + nav.ID_BYTES) < 7000


def test_the_sims_frequencies_and_ident_are_the_radios_report(sim):
    sim.reply()
    assert sim.bus("NAV1FREQ") == (110.3, *GOOD)
    assert sim.bus("NAV1STDFREQ") == (113.9, *GOOD)
    assert sim.bus("NAV1ID") == ("IBOS", *GOOD)
    assert sim.bus("NAV2FREQ") == (112.0, *GOOD)
    assert sim.bus("NAV2STDFREQ") == (117.2, *GOOD)
    assert sim.sent == []  # nothing was asked


def test_no_station_is_an_empty_bad_ident(sim):
    sim.reply()
    assert sim.bus("NAV2ID") == ("", False, True, False)
    # The station comes into range, then is lost again.
    sim.reply(nav2_id="CLE")
    assert sim.bus("NAV2ID") == ("CLE", *GOOD)
    sim.reply(nav2_id="")
    assert sim.bus("NAV2ID") == ("", False, True, False)


def test_nothing_is_written_until_every_dataref_is_heard(sim):
    radio = sim.nav.radios[0]
    sim.nav.feed(sim.index[(1, "act")], 11030.0)
    sim.nav.publish()
    assert not sim.db.get_raw_item("NAV1FREQ").written
    assert not sim.db.get_raw_item("NAV1ID").written
    assert not sim.nav.fresh(radio)


def test_a_silent_sim_writes_nothing(sim):
    sim.reply()
    sim.clock.t += nav.FRESH_S + 0.5
    before = sim.db.get_raw_item("NAV1FREQ").timestamp
    sim.nav.publish()
    assert sim.db.get_raw_item("NAV1FREQ").timestamp == before


# -- the pilot's requests -------------------------------------------------------


def test_a_standby_tune_is_sent_and_shows_when_the_sim_takes_it(sim):
    sim.reply()
    sim.ask("NAV1STDFREQSET", 116800)
    assert sim.packets() == [
        ("DREF", "sim/cockpit2/radios/actuators/nav1_standby_frequency_hz", 11680.0)]
    sim.reply(nav1_std=11680.0)
    assert sim.bus("NAV1STDFREQ") == (116.8, *GOOD)


def test_an_active_tune_is_sent_to_the_active_side(sim):
    sim.reply()
    sim.ask("NAV2FREQSET", 108100)
    assert sim.packets() == [
        ("DREF", "sim/cockpit2/radios/actuators/nav2_frequency_hz", 10810.0)]
    sim.reply(nav2_act=10810.0, nav2_id="IABC")
    assert sim.bus("NAV2FREQ") == (108.1, *GOOD)
    assert sim.bus("NAV2ID") == ("IABC", *GOOD)


def test_the_bus_never_shows_a_frequency_the_knob_has_left(sim):
    # The knob: 116.80, then 116.85, each sent on its own loop pass. A reply
    # that left the sim between the two tunes landing shows 116.80; the bus
    # keeps what it showed until the sim shows the tune it was sent last.
    sim.reply()
    sim.ask("NAV1STDFREQSET", 116800)
    sim.ask("NAV1STDFREQSET", 116850)
    assert len(sim.packets()) == 2
    sim.reply(nav1_std=11680.0)  # the first tune has landed, the second not
    assert sim.bus("NAV1STDFREQ") == (113.9, *GOOD)
    sim.reply(nav1_std=11685.0)
    assert sim.bus("NAV1STDFREQ") == (116.85, *GOOD)


def test_a_held_side_stays_fresh(sim):
    # While a request is on its way the bus keeps its value, but it is still
    # written each pass, so it does not go old.
    sim.reply()
    sim.ask("NAV1STDFREQSET", 116800)
    before = sim.db.get_raw_item("NAV1STDFREQ").timestamp
    sim.reply(dt=0.5)
    assert sim.db.get_raw_item("NAV1STDFREQ").timestamp != before
    assert sim.bus("NAV1STDFREQ") == (113.9, *GOOD)


def test_a_tune_the_sim_never_takes_is_let_go_after_the_settle_time(sim, caplog):
    sim.reply()
    sim.ask("NAV1FREQSET", 109900)
    with caplog.at_level(logging.INFO):
        for _ in range(int(nav.TUNE_SETTLE_S / 0.5) - 1):
            sim.reply(dt=0.5)
            assert sim.bus("NAV1FREQ")[0] == 110.3
        # Meanwhile the sim moved on its own: once the tune is let go the
        # bus shows the sim, not the request.
        sim.reply(dt=0.6, nav1_act=11110.0)
    assert sim.bus("NAV1FREQ") == (111.1, *GOOD)
    assert any("not taken" in r.getMessage() for r in caplog.records
               if r.levelno == logging.INFO)


def test_a_tune_made_in_the_sim_shows_at_once(sim):
    sim.reply()
    sim.reply(nav1_act=11410.0, nav1_std=10850.0)
    assert sim.bus("NAV1FREQ") == (114.1, *GOOD)
    assert sim.bus("NAV1STDFREQ") == (108.5, *GOOD)
    assert sim.sent == []


def test_the_same_frequency_asked_for_twice_is_sent_twice(sim):
    sim.reply()
    sim.ask("NAV1FREQSET", 113000)
    sim.ask("NAV1FREQSET", 113000)
    assert len(sim.packets()) == 2


def test_requests_outside_the_channel_plan_are_refused_not_sent(sim, caplog):
    sim.reply()
    with caplog.at_level(logging.WARNING):
        for value in (107950, 118000, 113920, 113, 0):
            sim.ask("NAV1STDFREQSET", value)
    assert sim.sent == []
    refused = [r for r in caplog.records
               if r.levelno == logging.WARNING and "refused" in r.getMessage()]
    assert len(refused) == 5


def test_a_fast_knob_sends_only_the_newest_standby_tune(sim):
    sim.reply()
    for khz in (113950, 114000, 114050):
        sim.db.write("NAV1STDFREQSET", khz)
    sim.nav.poll()
    assert sim.packets() == [
        ("DREF", "sim/cockpit2/radios/actuators/nav1_standby_frequency_hz", 11405.0)]


# -- SWAP -----------------------------------------------------------------------


def test_a_flag_change_does_not_send_the_swap_again(sim):
    # The same on NAV, with old (CMDREPLAY1, AER-7728).
    sim.reply()
    sim.db.write("NAVCMD1", "1 SWAP")
    item = sim.db.get_raw_item("NAVCMD1")
    item.old = True
    item.old = False
    sim.nav.poll()
    assert sim.packets() == [("CMND", "sim/radios/nav1_standy_flip")]


def test_swap_sends_the_flip_flop_and_the_bus_shows_the_sims_swap(sim):
    sim.reply()
    sim.ask("NAVCMD1", "7 SWAP")
    assert sim.packets() == [("CMND", "sim/radios/nav1_standy_flip")]
    sim.swap_in_sim(1)
    sim.reply(nav1_id="BOS")
    assert sim.bus("NAV1FREQ") == (113.9, *GOOD)
    assert sim.bus("NAV1STDFREQ") == (110.3, *GOOD)
    assert sim.bus("NAV1ID") == ("BOS", *GOOD)


def test_a_swap_never_shows_half_done(sim):
    # A reply carrying only the active side's new value (the standby's update
    # still in flight) must not show both sides on 113.90.
    sim.reply()
    sim.ask("NAVCMD1", "1 SWAP")
    sim.reply(nav1_act=11390.0)  # active moved, standby not yet
    assert sim.bus("NAV1FREQ")[0] == 110.3
    assert sim.bus("NAV1STDFREQ")[0] == 113.9
    sim.reply(nav1_std=11030.0)
    assert sim.bus("NAV1FREQ") == (113.9, *GOOD)
    assert sim.bus("NAV1STDFREQ") == (110.3, *GOOD)


def test_tune_then_swap_expects_the_new_standby_on_the_active_side(sim):
    # A Tessera page: dial a standby, press FLIP-FLOP, before the sim has
    # answered. The tune is sent before the swap, and the swap is expected to
    # land the tuned frequency on the active side.
    sim.reply()
    sim.db.write("NAV1STDFREQSET", 115000)
    sim.db.write("NAVCMD1", "2 SWAP")
    sim.nav.poll()
    assert sim.packets() == [
        ("DREF", "sim/cockpit2/radios/actuators/nav1_standby_frequency_hz", 11500.0),
        ("CMND", "sim/radios/nav1_standy_flip"),
    ]
    sim.reply(nav1_std=11500.0)  # the tune has landed, the swap not yet
    assert sim.bus("NAV1FREQ")[0] == 110.3
    assert sim.bus("NAV1STDFREQ")[0] == 113.9
    sim.reply(nav1_act=11500.0, nav1_std=11030.0)
    assert sim.bus("NAV1FREQ") == (115.0, *GOOD)
    assert sim.bus("NAV1STDFREQ") == (110.3, *GOOD)


def test_swap_then_tune_waits_for_both(sim):
    # FLIP-FLOP, then a new standby before the sim answered: the bus moves
    # once, to the swapped active side and the new standby.
    sim.reply()
    sim.db.write("NAVCMD1", "3 SWAP")
    sim.db.write("NAV1STDFREQSET", 112500)
    sim.nav.poll()
    sim.swap_in_sim(1)
    sim.reply()  # swapped; the standby tune not yet landed
    assert (sim.bus("NAV1FREQ")[0], sim.bus("NAV1STDFREQ")[0]) == (110.3, 113.9)
    sim.reply(nav1_std=11250.0)
    assert (sim.bus("NAV1FREQ")[0], sim.bus("NAV1STDFREQ")[0]) == (113.9, 112.5)


def test_a_swap_the_sim_never_makes_is_let_go(sim, caplog):
    sim.reply()
    sim.ask("NAVCMD1", "4 SWAP")
    with caplog.at_level(logging.INFO):
        for _ in range(3):
            sim.reply(dt=0.5)
            assert sim.bus("NAV1FREQ")[0] == 110.3
        sim.reply(dt=0.6)
    assert sim.bus("NAV1FREQ") == (110.3, *GOOD)
    assert sim.bus("NAV1STDFREQ") == (113.9, *GOOD)
    assert any("swap not taken" in r.getMessage() for r in caplog.records)
    # And the radio is not left linked: a tune made in the sim shows at once.
    sim.reply(nav1_act=11100.0)
    assert sim.bus("NAV1FREQ")[0] == 111.0


def test_two_swaps_are_two_flip_flops(sim):
    sim.reply()
    sim.ask("NAVCMD2", "1 SWAP")
    sim.ask("NAVCMD2", "2 SWAP")
    assert sim.packets() == [("CMND", "sim/radios/nav2_standy_flip")] * 2


def test_other_commands_are_refused(sim, caplog):
    sim.reply()
    with caplog.at_level(logging.WARNING):
        for line in ("3 FLIP", "SWAP", "x SWAP", "4"):
            sim.ask("NAVCMD1", line)
    assert sim.sent == []
    assert len([r for r in caplog.records if r.levelno == logging.WARNING]) == 4


def test_radios_config_keeps_only_those_radios(database):
    s = Sim(database, {"radios": [1]})
    try:
        assert [r.n for r in s.nav.radios] == [1]
        s.reply()
        assert s.bus("NAV1FREQ")[0] == 110.3
        assert not database.get_raw_item("NAV2FREQ").written
        s.ask("NAVCMD2", "1 SWAP")  # NAV2 is not this adapter's
        assert s.sent == []
    finally:
        s.nav.close()


def test_the_shipped_config_enables_it_with_both_radios():
    import yaml

    with open("src/fixgw/config/connections/xplane.yaml") as f:
        cfg = yaml.safe_load(f)
    block = next(v for v in cfg.values() if isinstance(v, dict) and "nav" in v)["nav"]
    assert block == {"enabled": True, "radios": [1, 2], "frequency_scale": 10.0}
