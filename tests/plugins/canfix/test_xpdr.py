"""The CAN-FIX transponder bridge (XPDR6, AER-8507).

doc/transponder_control_spec.md section 7 and canfix-spec as XPDR5 merged it
(ca9611c): with the transponder on CAN, each XPDRCMD verb that fits 274 is
its bit, CODE dddd is one Transponder Code Request on 308, and 1236-1239 are
the reported keys; with the transponder not on CAN, the keys go out on
1236-1239.  The installation is the plugin's `transponder:` setting.
"""

import json
import logging
import os
from types import SimpleNamespace

import can
import pytest
import yaml

import fixgw.plugins.canfix
from fixgw import cfg
from fixgw.plugins.canfix import xpdr
from tests.waiting import wait_until

NODE = 145
SPEC_JSON = os.path.join(os.path.dirname(__file__), "..", "..", "arch",
                         "canfix_spec", "canfix.json")


class FakeBus:
    def __init__(self):
        self.sent = []

    def send(self, msg):
        self.sent.append(msg)

    def flush_tx_buffer(self):
        pass


def parent(database):
    return SimpleNamespace(
        log=logging.getLogger("test.canfix.xpdr"),
        db_get_item=database.get_raw_item,
        db_callback_add=lambda key, fn, udata=None: database.callback_add(
            "canfix", key, fn, udata),
        db_callback_del=lambda key, fn, udata=None: database.callback_del(
            "canfix", key, fn, udata),
        mapping=SimpleNamespace(sendcount=0, senderrorcount=0),
        recvinvalidcount=0,
    )


def bridge(database, installation, head=1):
    b = xpdr.Bridge(parent(database), NODE, installation, head)
    bus = FakeBus()
    b.start(bus)
    return b, bus


def frame(canid, payload, node=0x40, index=0, function=0):
    return can.Message(arbitration_id=canid, is_extended_id=False,
                       data=bytes([node, index, function]) + bytes(payload))


def sent(bus):
    return [(m.arbitration_id, bytes(m.data)) for m in bus.sent]


@pytest.fixture
def on_can(database):
    b, bus = bridge(database, "on_can")
    yield b, bus
    b.stop()


@pytest.fixture
def not_on_can(database):
    # Not started: the test calls report() itself instead of the 0.5 s loop.
    b = xpdr.Bridge(parent(database), NODE, "not_on_can")
    b.bus = FakeBus()
    return b, b.bus


# -- the parameters are the spec's ------------------------------------------

def test_the_ids_are_canfix_spec_s_transponder_parameters():
    with open(SPEC_JSON) as f:
        spec = {p["id"]: p for p in json.load(f)["parameters"]}
    want = {
        xpdr.COMMANDS: ("Transponder Commands", "BYTE", 2),
        xpdr.CODE_REQUEST: ("Transponder Code Request", "USHORT[4]", 2),
        xpdr.CODE: ("Transponder Code", "USHORT[4]", 1),
        xpdr.STATUS: ("Transponder Status", "BYTE", 1),
        xpdr.FLTID: ("Transponder Flight ID", "CHAR[4]", 1),
        xpdr.ALT: ("Transponder Reported Altitude", "DINT", 1),
    }
    for canid, (name, dtype, count) in want.items():
        p = spec[canid]
        assert (p["name"], p["type"], p["count"]) == (name, dtype, count)
    bits = [r for r in spec[xpdr.COMMANDS]["remarks"] if r[:1] == "b" and " = " in r]
    named = {r.split(" = ")[1]: int(r[1]) for r in bits}
    assert named == {"IDENT": 0, "ALT": 1, "STBY": 2, "VFR": 3, "OFF": 4,
                     "Squat": 5, "ON": 6, "GND": 7}
    for key, bit in xpdr.BITS.items():
        assert named[key[-1]] == bit


# -- XPDRCMD to a transponder on CAN -----------------------------------------

def test_each_verb_that_fits_274_is_its_bit_one_frame_each(database, on_can):
    _b, bus = on_can
    lines = [("IDENT", 0), ("MODE ALT", 1), ("MODE STBY", 2), ("VFR", 3),
             ("MODE OFF", 4), ("MODE ON", 6), ("mode gnd", 7)]
    for seq, (line, _bit) in enumerate(lines, 1):
        database.write("XPDRCMD", "%d %s" % (seq, line))
    assert sent(bus) == [(274, bytes([NODE, 0, 0, 1 << bit])) for _l, bit in lines]


def test_the_same_press_twice_is_two_frames(database, on_can):
    _b, bus = on_can
    database.write("XPDRCMD", "1 IDENT")
    database.write("XPDRCMD", "2 IDENT")
    assert sent(bus) == [(274, bytes([NODE, 0, 0, 1]))] * 2


def test_a_code_is_one_transponder_code_request_frame(database, on_can):
    _b, bus = on_can
    database.write("XPDRCMD", "1 CODE 7700")
    database.write("XPDRCMD", "2 CODE 1200")
    database.write("XPDRCMD", "3 CODE 0000")
    assert sent(bus) == [(308, bytes([NODE, 0, 0, 7, 7, 0, 0])),
                         (308, bytes([NODE, 0, 0, 1, 2, 0, 0])),
                         (308, bytes([NODE, 0, 0, 0, 0, 0, 0]))]


def test_a_bad_command_sends_nothing(database, on_can):
    _b, bus = on_can
    for line in ("1 CODE 7780", "2 CODE 120", "3 CODE", "4 MODE TEST",
                 "5 IDENT now", "6 SQUAT", "IDENT", "7 FLTID N123456789",
                 "8 FLTID N-12"):
        database.write("XPDRCMD", line)
    assert sent(bus) == []


def test_a_flight_id_is_two_parameter_set_commands_index_0_then_1(database, on_can):
    _b, bus = on_can
    database.write("XPDRCMD", "1 FLTID n123ab")
    # 1238 is 0x4D6; index 1 rides in the top 5 bits of the id word.
    assert sent(bus) == [(0x6E0 + NODE, bytes([0x0C, 0xD6, 0x04]) + b"N123"),
                         (0x6E0 + NODE, bytes([0x0C, 0xD6, 0x0C]) + b"AB  ")]


def test_a_second_head_sends_on_275_and_309(database):
    b, bus = bridge(database, "on_can", head=2)
    database.write("XPDRCMD", "1 IDENT")
    database.write("XPDRCMD", "2 CODE 4521")
    b.stop()
    assert sent(bus) == [(275, bytes([NODE, 0, 0, 1])),
                         (309, bytes([NODE, 0, 0, 4, 5, 2, 1]))]


def test_a_quorum_follower_sends_nothing(database, on_can):
    _b, bus = on_can
    import fixgw.quorum as quorum
    quorum.leader = False
    try:
        database.write("XPDRCMD", "1 IDENT")
    finally:
        quorum.leader = True
    assert sent(bus) == []


# -- the transponder on CAN to the keys --------------------------------------

def test_1236_is_xpdrcode(database, on_can):
    b, _bus = on_can
    assert b.receive(frame(1236, [7, 6, 0, 0]))
    assert database.read("XPDRCODE")[0] == 7600
    assert database.read("XPDRCODE")[4] is False
    b.receive(frame(1236, [1, 2, 0, 0], function=xpdr.FAILURE))
    assert database.read("XPDRCODE")[0] == 1200 and database.read("XPDRCODE")[4]
    b.receive(frame(1236, [1, 2, 8, 0]))       # a digit over 7: no valid code
    assert database.read("XPDRCODE")[4]
    b.receive(frame(1236, [0, 4, 2, 1], function=xpdr.QUALITY))
    v = database.read("XPDRCODE")
    assert (v[0], v[3], v[4]) == (421, True, False)


def test_1237_is_mode_reply_ident_and_adsb(database, on_can):
    b, _bus = on_can

    def keys():
        return {k: database.read(k) for k in
                ("XPDRMODE", "XPDRREPLY", "XPDRIDENT", "XPDRADSB")}

    b.receive(frame(1237, [3 | 0x08 | 0x20]))      # ALT, replying, ADS-B out
    k = keys()
    assert [k[n][0] for n in k] == [3, True, False, True]
    assert not any(k[n][4] for n in k)
    b.receive(frame(1237, [4 | 0x10]))             # GND, IDENT running
    k = keys()
    assert [k[n][0] for n in k] == [4, False, True, False]
    b.receive(frame(1237, [3 | 0x80]))             # ADS-B Out fault
    k = keys()
    assert [k[n][4] for n in k] == [False, False, False, True]
    b.receive(frame(1237, [3 | 0x40]))             # transponder fault
    assert all(v[4] for v in keys().values())
    b.receive(frame(1237, [6]))                    # an unused mode number
    assert database.read("XPDRMODE")[4]
    b.receive(frame(1237, [1]))                    # a cleared fault clears
    k = keys()
    assert k["XPDRMODE"][0] == 1 and not any(v[4] for v in k.values())


def test_1238_takes_a_flight_id_only_from_index_1_after_index_0(database, on_can):
    b, _bus = on_can
    database.write("XPDRFLTID", "OLD")
    b.receive(frame(1238, b"AB  ", index=1))       # no index 0 before it
    assert database.read("XPDRFLTID")[0] == "OLD"
    b.receive(frame(1238, b"N123", index=0))
    assert database.read("XPDRFLTID")[0] == "OLD"   # never half of one
    b.receive(frame(1238, b"AB  ", index=1))
    assert database.read("XPDRFLTID")[0] == "N123AB"
    b.receive(frame(1238, b"    ", index=0))
    b.receive(frame(1238, b"    ", index=1))
    assert database.read("XPDRFLTID")[0] == ""      # all spaces: no flight ID


def test_1239_is_xpdralt(database, on_can):
    b, _bus = on_can
    b.receive(frame(1239, (-700).to_bytes(4, "little", signed=True)))
    assert database.read("XPDRALT")[0] == -700
    b.receive(frame(1239, (12300).to_bytes(4, "little", signed=True)))
    assert database.read("XPDRALT")[0] == 12300


def test_a_report_write_names_the_sending_node(database, on_can):
    b, _bus = on_can
    b.receive(frame(1236, [1, 2, 0, 0], node=0x52))
    assert database.get_raw_item("XPDRCODE").writers == ["canfix:0x52"]


# -- the keys to CAN, for a transponder that is not on it --------------------

def test_fresh_keys_go_out_on_1236_1237_and_1238(database, not_on_can):
    b, bus = not_on_can
    database.write("XPDRCODE", 7500)
    database.write("XPDRMODE", 3)
    database.write("XPDRREPLY", True)
    database.write("XPDRIDENT", False)
    database.write("XPDRADSB", True)
    database.write("XPDRFLTID", "N123AB")
    b.report()
    assert sent(bus) == [
        (1236, bytes([NODE, 0, 0, 7, 5, 0, 0])),
        (1237, bytes([NODE, 0, 0, 3 | 0x08 | 0x20])),
        (1238, bytes([NODE, 0, 0]) + b"N123"),
        (1238, bytes([NODE, 1, 0]) + b"AB  "),
    ]


def test_1239_goes_out_only_once_something_writes_xpdralt(database, not_on_can):
    b, bus = not_on_can
    b.report()
    assert 1239 not in [m.arbitration_id for m in bus.sent]
    database.write("XPDRALT", -300)
    b.report()
    assert sent(bus)[-1] == (1239, bytes([NODE, 0, 0])
                             + (-300).to_bytes(4, "little", signed=True))


def test_an_old_key_is_not_sent(database, not_on_can):
    b, bus = not_on_can
    database.write("XPDRCODE", 1200)
    database.get_raw_item("XPDRCODE").set(1200, old=True)
    b.report()
    assert 1236 not in [m.arbitration_id for m in bus.sent]


def test_failed_keys_carry_the_failure_bit_and_the_fault_bits(database, not_on_can):
    b, bus = not_on_can
    for key, value in (("XPDRCODE", 1200), ("XPDRMODE", 3), ("XPDRREPLY", True),
                       ("XPDRIDENT", False)):
        database.get_raw_item(key).set(value, old=False, bad=False, fail=True)
    b.report()
    out = dict(sent(bus))
    assert out[1236] == bytes([NODE, 0, xpdr.FAILURE, 1, 2, 0, 0])
    # b6 transponder fault; b7 because XPDRADSB was never written.  A failed
    # reply or IDENT key never lights its bit.
    assert out[1237] == bytes([NODE, 0, xpdr.FAILURE, 3 | 0x40 | 0x80])


def test_the_reports_round_trip_through_a_transponder_on_can(database):
    sender = xpdr.Bridge(parent(database), NODE, "not_on_can")
    sender.bus = FakeBus()
    values = {"XPDRCODE": 7177, "XPDRMODE": 4, "XPDRREPLY": True,
              "XPDRIDENT": True, "XPDRADSB": False, "XPDRFLTID": "AER8507",
              "XPDRALT": 4500}
    for key, value in values.items():
        database.write(key, value)
    sender.report()
    for key, value in (("XPDRCODE", 1200), ("XPDRMODE", 1), ("XPDRREPLY", False),
                       ("XPDRIDENT", False), ("XPDRADSB", True),
                       ("XPDRFLTID", "X"), ("XPDRALT", 0)):
        database.write(key, value)
    receiver, _bus = bridge(database, "on_can")
    for msg in sender.bus.sent:
        assert receiver.receive(msg)
    receiver.stop()
    assert {k: database.read(k)[0] for k in values} == values
    assert not any(database.read(k)[4] for k in values)


# -- the installation is the plugin's config ---------------------------------

def plugin_config(installation):
    return """
    load: yes
    module: fixgw.plugins.canfix
    interface: virtual
    channel: tcanx
    mapfile: 'tests/config/canfix/map.yaml'
    node: 145
    device: 145
    revision: 0
    model: 0
    CONFIGPATH: ''
    transponder: %s
    """ % installation


@pytest.fixture
def live(database, request):
    cc, meta = cfg.from_yaml(plugin_config(request.param), metadata=True)
    pl = fixgw.plugins.canfix.Plugin("canfix", cc, meta)
    pl.start()
    bus = can.Bus(cc["channel"], interface=cc["interface"])
    wait_until(pl.is_running)
    yield pl, bus
    pl.stop()
    bus.shutdown()


def drain(bus, timeout=0.3):
    out = []
    while True:
        msg = bus.recv(timeout)
        if msg is None:
            return out
        out.append((msg.arbitration_id, bytes(msg.data)))


@pytest.mark.parametrize("live", ["on_can"], indirect=True)
def test_on_can_the_plugin_sends_commands_and_writes_reports(database, live):
    pl, bus = live
    database.write("XPDRCMD", "1 MODE ALT")
    database.write("XPDRCMD", "2 CODE 1234")
    assert drain(bus) == [(274, bytes([NODE, 0, 0, 0x02])),
                          (308, bytes([NODE, 0, 0, 1, 2, 3, 4]))]
    bus.send(frame(1236, [4, 5, 7, 1]))
    wait_until(lambda: database.read("XPDRCODE")[0] == 4571)
    assert database.read("XPDRCODE")[0] == 4571


@pytest.mark.parametrize("live", ["not_on_can"], indirect=True)
def test_not_on_can_the_plugin_sends_the_keys_and_ignores_reports(database, live):
    pl, bus = live
    database.write("XPDRCODE", 2200)
    database.write("XPDRMODE", 2)
    got = drain(bus, timeout=1.2)
    assert (1236, bytes([NODE, 0, 0, 2, 2, 0, 0])) in got
    assert (1237, bytes([NODE, 0, 0, 0x02 | 0x80])) in got
    database.write("XPDRCMD", "1 IDENT")
    bus.send(frame(1236, [7, 7, 0, 0]))
    got = drain(bus, timeout=0.3)
    assert 274 not in [canid for canid, _d in got]
    assert database.read("XPDRCODE")[0] == 2200


@pytest.mark.parametrize("live", ["none"], indirect=True)
def test_none_sends_and_writes_nothing(database, live):
    pl, bus = live
    database.write("XPDRCODE", 2200)
    database.write("XPDRMODE", 2)
    database.write("XPDRCMD", "1 IDENT")
    bus.send(frame(1236, [7, 7, 0, 0]))
    assert drain(bus, timeout=1.2) == []
    assert database.read("XPDRCODE")[0] == 2200


def test_the_shipped_config_names_an_installation():
    with open("src/fixgw/config/connections/canfix.yaml") as f:
        conf = yaml.safe_load(f)["canfix"]
    assert conf["transponder"] in xpdr.INSTALLATIONS
    assert conf["transponder"] == "none"


def test_an_unknown_installation_is_refused(database):
    with pytest.raises(ValueError, match="transponder"):
        xpdr.Bridge(parent(database), NODE, "maybe")
    with pytest.raises(ValueError, match="transponder_head"):
        xpdr.Bridge(parent(database), NODE, "on_can", head=3)


def test_a_database_without_the_transponder_keys_turns_the_bridge_off(database, caplog):
    p = parent(database)

    def get(key):
        if key == "XPDRCMD":
            raise KeyError(key)
        return database.get_raw_item(key)

    p.db_get_item = get
    b = xpdr.Bridge(p, NODE, "on_can")
    with caplog.at_level(logging.ERROR):
        b.start(FakeBus())
    assert b.installation == "none"
    assert not b.receive(frame(1236, [7, 7, 0, 0]))
    assert any("XPDRCMD" in r.getMessage() for r in caplog.records
               if r.levelno == logging.ERROR)
    b.stop()
