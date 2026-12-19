"""X-Plane as the transponder (XPDR1, AER-8407).

The adapter writes the transponder's code, mode, reply light, IDENT and
flight ID from the sim, and sends the pilot's XPDRCMD requests to the sim.
These tests run it on the real database the default configuration loads, so
every key is read back with its real type, range and tol.  The sim is a dict
of dataref values fed through the same RREF indices the adapter subscribes,
and it takes a DREF or the IDENT command as X-Plane does, when asked to.
"""

import logging
import struct

import pytest

import fixgw.plugin as plugin_base
from fixgw.plugins.xplane import xpdr

# Squawking 1200 in ALT, replying, no IDENT, flight ID N123AB, working.
STATE = {"code": 1200.0, "mode": 3.0, "ident": 0.0, "light": 1.0,
         "fault": 0.0, "fltid": "N123AB"}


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
        self.xpdr = xpdr.Xpdr(self.parent, self.sent.append, config,
                              clock=self.clock)
        self.state = dict(STATE)
        self.index = {name: i for i, name in self.xpdr.refs.items()}
        self.taken = 0  # packets the sim has acted on

    def values(self):
        """Every dataref, as X-Plane would report it."""
        out = {k: self.state[k] for k in ("code", "mode", "ident", "light",
                                          "fault")}
        fltid = self.state["fltid"].encode("ascii")
        for i in range(xpdr.FLTID_BYTES):
            out[f"id{i}"] = float(fltid[i]) if i < len(fltid) else 0.0
        return out

    def reply(self, dt=0.1, skip=(), **changes):
        """Advance the clock, apply changes, deliver a reply (less the
        datarefs in ``skip``)."""
        self.clock.t += dt
        self.state.update(changes)
        for name, value in self.values().items():
            if name not in skip:
                assert self.xpdr.feed(self.index[name], value)
        self.xpdr.publish()

    def take(self):
        """The sim acts on every packet sent since it last did, as X-Plane
        does with a DREF or a CMND."""
        fltid = list(self.state["fltid"].ljust(xpdr.FLTID_BYTES, "\0"))
        for p in self.packets()[self.taken:]:
            if p[0] == "CMND":
                assert p[1] == xpdr.IDENT_CMND
                self.state["ident"] = 1.0
            elif p[1] == xpdr.CODE_DREF:
                self.state["code"] = p[2]
            elif p[1] == xpdr.MODE_DREF:
                self.state["mode"] = p[2]
            else:
                i = int(p[1].rsplit("[", 1)[1].rstrip("]"))
                fltid[i] = chr(int(p[2]))
        self.state["fltid"] = "".join(fltid).split("\0", 1)[0]
        self.taken = len(self.sent)

    def ask(self, line):
        """A pilot's request on the bus, sent at the plugin loop's next pass."""
        self.db.write("XPDRCMD", line)
        self.xpdr.poll()

    def bus(self, key):
        """(value, old, bad, fail) as the bus reads them."""
        r = self.db.read(key)
        return (r[0], r[2], r[3], r[4])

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
    s.xpdr.close()


GOOD = (False, False, False)
FAILED = (False, False, True)
REPORTED = ("XPDRCODE", "XPDRMODE", "XPDRREPLY", "XPDRIDENT", "XPDRFLTID")


def test_the_transponder_datarefs_are_subscribed_once(sim):
    subs = sim.xpdr.subscriptions()
    paths = sorted(d for _i, d in subs)
    for path in ("sim/cockpit2/radios/actuators/transponder_code",
                 "sim/cockpit2/radios/actuators/transponder_mode",
                 "sim/cockpit2/radios/indicators/transponder_id",
                 "sim/cockpit/radios/transponder_light",
                 "sim/operation/failures/rel_xpndr"):
        assert path in paths
    for i in range(8):
        assert f"sim/cockpit2/radios/actuators/flight_id[{i}]" in paths
    assert len(paths) == 13
    assert len({i for i, _d in subs}) == len(subs)


def test_the_rref_range_is_8000_clear_of_every_other():
    from fixgw.plugins.xplane import crossfill, nav
    from fixgw.tools.lanesim import truth

    assert xpdr.XPDR_RREF_BASE == 8000
    assert xpdr.XPDR_RREF_BASE > nav.NAV_RREF_BASE + 100
    assert xpdr.XPDR_RREF_BASE > crossfill.IDENT_RREF_BASE + crossfill.IDENT_LEN
    assert xpdr.XPDR_RREF_BASE > truth.RREF_BASE + len(truth.XPLANE_DATAREFS)


def test_the_sims_transponder_is_the_report(sim):
    sim.reply()
    assert sim.bus("XPDRCODE") == (1200, *GOOD)
    assert sim.bus("XPDRMODE") == (3, *GOOD)
    assert sim.bus("XPDRREPLY") == (True, *GOOD)
    assert sim.bus("XPDRIDENT") == (False, *GOOD)
    assert sim.bus("XPDRFLTID") == ("N123AB", *GOOD)
    assert sim.sent == []  # nothing was asked


def test_each_sim_mode_maps_to_the_contracts(sim):
    # off, stdby, on, alt, test, GND, TA only, TA/RA
    for sim_mode, bus in ((0, 0), (1, 1), (2, 2), (3, 3), (4, 5), (5, 4),
                          (6, 3), (7, 3)):
        sim.reply(mode=float(sim_mode))
        assert sim.bus("XPDRMODE") == (bus, *GOOD), sim_mode


def test_a_mode_the_contract_does_not_know_is_failed(sim):
    sim.reply(mode=9.0)
    assert sim.bus("XPDRMODE")[3] is True
    sim.reply(mode=3.0)
    assert sim.bus("XPDRMODE") == (3, *GOOD)


def test_a_reported_code_with_a_digit_8_or_9_is_failed(sim):
    for code in (1280.0, 7900.0):
        sim.reply(code=code)
        assert sim.bus("XPDRCODE")[3] is True, code
    sim.reply(code=4521.0)
    assert sim.bus("XPDRCODE") == (4521, *GOOD)


def test_nothing_is_written_until_every_dataref_is_heard(sim):
    sim.reply(skip=("id7",))
    for key in REPORTED:
        assert not sim.db.get_raw_item(key).written, key
    sim.reply()
    assert sim.bus("XPDRCODE") == (1200, *GOOD)


def test_stale_data_writes_nothing(sim):
    sim.reply()
    item = sim.db.get_raw_item("XPDRCODE")
    stamp = item.timestamp
    # The code stops arriving; 1.1 s later the rest still does.
    sim.reply(dt=1.1, skip=("code",), mode=1.0)
    assert sim.bus("XPDRMODE") == (3, *GOOD)  # nothing written, not even mode
    assert item.timestamp == stamp


def test_a_failed_transponder_writes_every_reported_key_fail(sim):
    sim.reply()
    sim.reply(fault=6.0)
    for key in REPORTED:
        assert sim.bus(key)[1:] == FAILED, key
    # A cleared fault clears.
    sim.reply(fault=0.0)
    for key in REPORTED:
        assert sim.bus(key)[1:] == GOOD, key


def test_a_failure_armed_but_not_failed_is_working(sim):
    for armed in (1.0, 2.0, 3.0, 4.0, 5.0):  # MTBF, at a time, ... : not yet
        sim.reply(fault=armed)
        assert sim.bus("XPDRCODE") == (1200, *GOOD), armed


# -- the requests ---------------------------------------------------------

def test_code_is_sent_whole_and_shows_when_the_sim_takes_it(sim):
    sim.reply()
    sim.ask("1 CODE 4521")
    assert sim.packets() == [("DREF", xpdr.CODE_DREF, 4521.0)]
    sim.reply()  # a reply already in flight still holds 1200
    assert sim.bus("XPDRCODE") == (1200, *GOOD)
    sim.take()
    sim.reply()
    assert sim.bus("XPDRCODE") == (4521, *GOOD)


def test_code_0000_is_a_code(sim):
    sim.reply()
    sim.ask("1 CODE 0000")
    assert sim.packets() == [("DREF", xpdr.CODE_DREF, 0.0)]


def test_special_codes_are_sent_like_any_other(sim):
    sim.reply()
    for seq, code in enumerate(("7500", "7600", "7700", "7777"), 1):
        sim.ask(f"{seq} CODE {code}")
    assert [p[2] for p in sim.packets()] == [7500.0, 7600.0, 7700.0, 7777.0]


def test_the_bus_never_shows_a_code_the_pilot_has_left(sim):
    """Two codes in flight: the sim has taken the first, not the second.
    The bus keeps the code it showed, never the one the pilot left."""
    sim.reply()
    sim.ask("1 CODE 4521")
    sim.take()
    sim.ask("2 CODE 3300")
    sim.reply()  # the sim reports 4521: taken, but already left
    assert sim.bus("XPDRCODE") == (1200, *GOOD)
    sim.take()
    sim.reply()
    assert sim.bus("XPDRCODE") == (3300, *GOOD)


def test_a_held_code_stays_fresh(sim):
    sim.reply()
    sim.ask("1 CODE 4521")
    for _ in range(15):  # 1.5 s of replies, longer than nothing would last
        sim.reply()
        assert sim.bus("XPDRCODE") == (1200, *GOOD)


def test_a_code_the_sim_never_takes_is_let_go_after_2_s(sim, caplog):
    sim.reply()
    sim.ask("1 CODE 4521")
    sim.take()
    sim.ask("2 CODE 3300")  # never taken
    sim.reply(dt=1.9)
    assert sim.bus("XPDRCODE") == (1200, *GOOD)
    with caplog.at_level(logging.INFO):
        sim.reply(dt=0.2)
    assert sim.bus("XPDRCODE") == (4521, *GOOD)
    assert "not taken" in caplog.text
    assert xpdr.SETTLE_S == 2.0


def test_a_code_made_in_the_sim_shows_at_once(sim):
    sim.reply()
    sim.reply(code=2000.0)
    assert sim.bus("XPDRCODE") == (2000, *GOOD)


def test_the_same_code_asked_for_twice_is_sent_twice(sim):
    sim.reply()
    sim.ask("1 CODE 4521")
    sim.ask("2 CODE 4521")
    assert sim.packets() == [("DREF", xpdr.CODE_DREF, 4521.0)] * 2


def test_a_flag_change_does_not_send_the_code_again(sim):
    sim.reply()
    sim.ask("1 CODE 4521")
    sim.db.get_raw_item("XPDRCMD").bad = True
    sim.xpdr.poll()
    assert len(sim.sent) == 1


def test_a_code_that_is_not_four_digits_0_to_7_is_refused_not_sent(sim, caplog):
    sim.reply()
    with caplog.at_level(logging.WARNING):
        for seq, code in enumerate(("1280", "7900", "8000", "120", "12000",
                                    "12a0", "-120"), 1):
            sim.ask(f"{seq} CODE {code}")
    assert sim.sent == []
    assert caplog.text.count("refused") == 7
    sim.reply(dt=2.5)
    assert sim.bus("XPDRCODE") == (1200, *GOOD)  # the report, unchanged


def test_vfr_sets_the_configured_vfr_code(database):
    for config, want in ((None, 1200.0), ({"vfr_code": 1202}, 1202.0),
                         ({"vfr_code": "0277"}, 277.0)):
        s = Sim(database, config)
        s.reply()
        s.ask("1 VFR")
        assert s.packets() == [("DREF", xpdr.CODE_DREF, want)], config
        s.take()
        s.reply()
        assert s.bus("XPDRCODE") == (int(want), *GOOD)
        s.xpdr.close()


def test_a_vfr_code_with_a_digit_8_or_9_keeps_the_adapter_off(database, caplog):
    parent = plugin_base.PluginBase("xplane", {}, {})
    with caplog.at_level(logging.ERROR):
        for bad in (1280, 7900, "12x0", 17777, -1):
            a = xpdr.Xpdr(parent, lambda p: None, {"vfr_code": bad})
            assert not a.enabled, bad
            a.close()
    assert caplog.text.count("vfr_code") == 5


def test_mode_is_sent_and_shows_when_the_sim_takes_it(sim):
    sim.reply()
    for seq, (verb, sim_mode, bus) in enumerate(
            (("STBY", 1, 1), ("ON", 2, 2), ("GND", 5, 4), ("OFF", 0, 0),
             ("ALT", 3, 3)), 1):
        sim.ask(f"{seq} MODE {verb.lower() if seq == 2 else verb}")
        assert sim.packets()[-1] == ("DREF", xpdr.MODE_DREF, float(sim_mode))
        sim.take()
        sim.reply()
        assert sim.bus("XPDRMODE") == (bus, *GOOD), verb


def test_the_bus_never_shows_a_mode_the_pilot_has_left(sim):
    sim.reply()  # ALT
    sim.ask("1 MODE STBY")
    sim.take()
    sim.ask("2 MODE ON")
    sim.reply()  # the sim reports STBY: taken, but already left
    assert sim.bus("XPDRMODE") == (3, *GOOD)
    sim.take()
    sim.reply()
    assert sim.bus("XPDRMODE") == (2, *GOOD)


def test_a_mode_the_sim_never_takes_is_let_go_after_2_s(sim, caplog):
    sim.reply()
    sim.ask("1 MODE GND")
    sim.reply(dt=1.9)
    assert sim.bus("XPDRMODE") == (3, *GOOD)
    with caplog.at_level(logging.INFO):
        sim.reply(dt=0.2)
    assert sim.bus("XPDRMODE") == (3, *GOOD)
    assert "not taken" in caplog.text
    assert sim.xpdr.pending["mode"] is None


def test_ident_sends_the_command_and_lights_from_the_report(sim):
    sim.reply()
    sim.ask("1 IDENT")
    assert sim.packets() == [("CMND", "sim/transponder/transponder_ident")]
    sim.reply()
    assert sim.bus("XPDRIDENT") == (False, *GOOD)  # not until the sim says
    sim.take()
    sim.reply()
    assert sim.bus("XPDRIDENT") == (True, *GOOD)
    sim.reply(ident=0.0)
    assert sim.bus("XPDRIDENT") == (False, *GOOD)


def test_two_idents_are_two_presses(sim):
    sim.reply()
    sim.ask("1 IDENT")
    sim.ask("2 IDENT")
    assert sim.packets() == [("CMND", xpdr.IDENT_CMND)] * 2


def test_the_reply_light_is_xpdrreply(sim):
    sim.reply(light=0.0)
    assert sim.bus("XPDRREPLY") == (False, *GOOD)
    sim.reply(light=1.0)
    assert sim.bus("XPDRREPLY") == (True, *GOOD)


def test_the_reply_light_reads_false_in_off_and_stby(sim):
    """X-Plane's light keeps blinking in OFF and STBY (XPB-031, session
    e860bd54fc9b); a transponder there does not reply."""
    for sim_mode, lit in ((0, False), (1, False), (2, True), (3, True),
                          (4, True), (5, True), (6, True), (7, True)):
        sim.reply(mode=float(sim_mode), light=1.0)
        assert sim.bus("XPDRREPLY") == (lit, *GOOD), sim_mode


def test_fltid_is_written_byte_by_byte_and_shows_from_the_report(sim):
    sim.reply()
    sim.ask("1 FLTID mpx7")
    assert sim.packets() == [
        ("DREF", f"sim/cockpit2/radios/actuators/flight_id[{i}]", float(b))
        for i, b in enumerate(b"MPX7\0\0\0\0")]
    sim.take()
    sim.reply()
    assert sim.bus("XPDRFLTID") == ("MPX7", *GOOD)


def test_a_fltid_over_7_characters_or_not_alphanumeric_is_refused(sim, caplog):
    sim.reply()
    with caplog.at_level(logging.WARNING):
        sim.ask("1 FLTID N12345AB")
        sim.ask("2 FLTID N-123")
        sim.ask("3 FLTID")
        sim.ask("4 FLTID N1 N2")
    assert sim.sent == []
    assert caplog.text.count("refused") == 4
    sim.ask("5 FLTID N12345A")  # 7 is X-Plane's limit
    assert len(sim.sent) == 8


def test_unknown_verbs_modes_and_lines_are_refused(sim, caplog):
    sim.reply()
    with caplog.at_level(logging.WARNING):
        for seq, line in enumerate(("SQUAWK 1200", "MODE TEST", "MODE TARA",
                                    "MODE", "IDENT NOW", "VFR 1200",
                                    "CODE 1200 1300"), 1):
            sim.ask(f"{seq} {line}")
        sim.ask("CODE 1200")  # no seq
        sim.ask("x CODE 1200")
    assert sim.sent == []
    assert caplog.text.count("refused") == 9


def test_the_adapter_is_off_by_default_in_the_shipped_config():
    import yaml

    with open("src/fixgw/config/connections/xplane.yaml") as f:
        block = yaml.safe_load(f)["xplane"]["xpdr"]
    assert block == {"enabled": False, "vfr_code": 1200}


def test_it_is_one_adapters_entry():
    from fixgw.plugins import xplane

    entries = {e.name: e for e in xplane.ADAPTERS}
    assert "xpdr" in entries
    assert entries["xpdr"].wanted({}) is False
    assert entries["xpdr"].wanted({"enabled": True}) is True
