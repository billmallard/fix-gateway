#  Copyright (c) 2018 Phil Birkelbach
#
#  This program is free software; you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation; either version 2 of the License, or
#  (at your option) any later version.
#
#  This program is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with this program; if not, write to the Free Software
#  Foundation, Inc., 59 Temple Place - Suite 330, Boston, MA 02111-1307, USA.

import yaml
import random
import re
import can
import canfix
from fixgw import cfg

import pytest
import fixgw.plugins.canfix
import fixgw.quorum as quorum
from tests.waiting import wait_until

from unittest.mock import MagicMock, patch
import logging





def string2data(s):
    b = bytearray()
    for x in range(0, len(s), 2):
        b.append(int(s[x : x + 2], 16))  # noqa: E203
    return b


def test_missing_mapfile(bad_mapfile_config_data):
    with pytest.raises(Exception):
        bad_cc = yaml.safe_load(bad_mapfile_config_data)
        bad_pl = fixgw.plugins.canfix.Plugin("canfix", bad_cc)
        bad_pl.start()


def _read_value(database, fixid):
    x = database.read(fixid)
    if "." in fixid:
        return x
    return x[0]


def test_parameter_writes(plugin,ptests_data,database):
    """FIXGW-CANFIX-005 | Parameter writes."""
    for n, param in enumerate(ptests_data, start=1):
        msg = can.Message(is_extended_id=False, arbitration_id=param[1])
        msg.data = string2data(param[2])
        plugin.bus.send(msg)
        wait_until(
            lambda: plugin.pl.recvcount == n
            and abs(_read_value(database, param[0]) - param[3]) <= param[4],
            message=f"frame {n} received and {param[0]} == {param[3]}",
        )
        val = _read_value(database, param[0])
        assert abs(val - param[3]) <= param[4]

    status = plugin.pl.get_status()
    assert status["Received Frames"] == len(ptests_data)
    assert status["Ignored Frames"] == 0
    assert status["Invalid Frames"] == 0
    assert status["Sent Frames"] == 0
    assert status["Send Error Count"] == 0


def test_unowned_outputs(plugin,database):
    database.write("BARO", 30.04)
    msg = plugin.bus.recv(1.0)
    assert msg.arbitration_id == plugin.node + 1760
    assert msg.data == bytearray([12, 0x90, 0x01, 0x58, 0x75])
    status = plugin.pl.get_status()
    assert status["Received Frames"] == 0
    assert status["Ignored Frames"] == 0
    assert status["Invalid Frames"] == 0
    assert status["Sent Frames"] == 1
    assert status["Send Error Count"] == 0

def test_block_sending_on_receive(plugin,database):
    # Dont send on the bus, what we just got from the bus
    index = 0
    canid = 0x190
    nodeid = 0x91
    #code = (index // 32) + 0x0C
    # Setup the can message as node specific
    msg = can.Message(arbitration_id=0x6E0 + nodeid, is_extended_id=False)
    # Set the message data
    msg.data = bytearray([12, 0x90, 0x01, 0x0C, 0x7B])
    plugin.bus.send(msg)
    msg2 = plugin.bus.recv(0.3)
    msg3 = plugin.bus.recv(0.3)
    assert database.read("BARO")[0] == 31.50
    assert msg2 is None
    assert msg3 is None

def test_all_frame_ids(plugin):
    """Loop through every CAN ID and every length of data with random data"""
    random.seed(14)  # We want deterministic input for testing
    # Not all ids are usable this causes a warning.
    # Need to only use known ids accroding to canfix library
    # Check against venv/lib/python3.10/site-packages/canfix/protocol.py parameters[pid]
    import canfix.protocol
    count = 0
    for id in range(2048):
        if id in canfix.protocol.parameters:
            for dsize in range(9):
                msg = can.Message(is_extended_id=False, arbitration_id=id)
                for x in range(dsize):
                    msg.data.append(random.randrange(255))
                msg.dlc = dsize
                plugin.bus.send(msg)
                count += 1

    def counts_landed():
        status = plugin.pl.get_status()
        return (
            count - 1 <= status["Received Frames"] < count + 1
            and 3293 <= status["Ignored Frames"] <= 3294
            and 14 <= status["Invalid Frames"] <= 15
        )

    # The receiving thread works through the burst; wait until its counts land.
    wait_until(counts_landed, message="frame counts in the asserted ranges")
    status = plugin.pl.get_status()
    assert status["Received Frames"] >= (count -1) and status["Received Frames"] < ( count + 1)
    assert status["Ignored Frames"] >= 3293 and status["Ignored Frames"] <= 3294
    assert status["Invalid Frames"] >= 14 and status["Invalid Frames"] <= 15
    # Database could send messages based on TOL
    # maybe we should have mechanism to disable
    # sending based on TOL during testing?
    # Maybe just using a mapfile with no outputs would work?
    #assert status["Sent Frames"] == 0
    #assert status["Send Error Count"] == 0


# TODO Add asserts above


def test_ignore_quorum_messages_when_diabled(plugin,database,qtests_data):
    for n, param in enumerate(qtests_data, start=1):
        p = canfix.NodeStatus()
        p.sendNode = param[1]
        p.parameter = 0x09
        p.value = param[2]
        plugin.bus.send(p.msg)
        # The frame has been handled once the plugin has counted it ignored.
        wait_until(lambda: plugin.pl.recvcount == n and plugin.pl.recvignorecount == n)
        x = database.read(param[0])
        # Nothing should change since we are not accepting the messages
        assert x[0] == 0
    status = plugin.pl.get_status()
    # All received frames should be ignored
    assert status["Received Frames"] == len(qtests_data)
    assert status["Ignored Frames"] == len(qtests_data)
    assert status["Invalid Frames"] == 0
    assert status["Sent Frames"] == 0
    assert status["Send Error Count"] == 0


def test_accept_quorum_mssages_when_enabled(plugin,database,qtests_data):
    # quorum.enabled is read per frame by the plugin thread: nothing to wait for.
    quorum.enabled = True
    p = canfix.NodeStatus()
    # keep track of the frames we should ignore
    ignoreframes = 0
    for n, param in enumerate(qtests_data, start=1):
        if param[1] == quorum.nodeid:
            ignoreframes += 1
        p.sendNode = param[1]
        p.parameter = 0x09
        p.value = param[2]
        plugin.bus.send(p.msg)
        # Handled: our own vote is counted ignored, another node's lands in the db.
        if param[2] == 1:
            wait_until(lambda: plugin.pl.recvcount == n and plugin.pl.recvignorecount == ignoreframes)
        else:
            wait_until(lambda: plugin.pl.recvcount == n and database.read(param[0])[0] == param[2])
        x = database.read(param[0])
        if param[2] == 1:
            assert x[0] == 0
        else:
            assert x[0] == param[2]
    status = plugin.pl.get_status()
    assert status["Received Frames"] == len(qtests_data)
    assert status["Ignored Frames"] == ignoreframes
    assert status["Invalid Frames"] == 0
    assert status["Sent Frames"] == 0
    assert status["Send Error Count"] == 0

def test_send_outputs_that_require_leader(plugin,database,caplog):
    # Test that outputs with leader_required = True
    # only send when lader is True
    # The quorum flags are read when the output callback fires: nothing to wait for.
    quorum.enabled = True
    quorum.leader = True
    with caplog.at_level(logging.DEBUG):
        database.write("WPNAME", "TEST1")
        msg = plugin.bus.recv(0.3)
        assert "Output WPNAME: sent value: 'TEST1'"  in caplog.text

    quorum.leader = False 
    with caplog.at_level(logging.DEBUG):
        database.write("WPNAME", "TEST2")
        msg = plugin.bus.recv(0.3)
        assert "blocked Output WPNAME: TEST2" in caplog.text
    status = plugin.pl.get_status()
    assert status["Received Frames"] == 0
    assert status["Ignored Frames"] == 0
    assert status["Invalid Frames"] == 0
    assert status["Sent Frames"] == 1
    assert status["Send Error Count"] == 0

def test_reject_invalid_quorum_mssages_when_enabled(plugin, database, caplog):
    quorum.enabled = True
    p = canfix.NodeStatus()
    p.parameter = 0x09
    # keep track of the frames we should ignore
    sentframes = 0
    invalidframes = 0
    # Test invalid value 101
    p.sendNode = 5
    p.value = 101
    plugin.bus.send(p.msg)
    invalidframes += 1
    sentframes += 1
    wait_until(lambda: plugin.pl.recvinvalidcount == invalidframes)
    assert database.read("QVOTE5")[0] == 0
    # Test invalid value 0
    p.value = 0
    plugin.bus.send(p.msg)
    invalidframes += 1
    sentframes += 1
    wait_until(lambda: plugin.pl.recvinvalidcount == invalidframes)
    assert database.read("QVOTE5")[0] == 0

    # Test DB not configured for 6 nodes
    p.sendNode = 6
    p.value = 6
    invalidframes += 1
    sentframes += 1
    with caplog.at_level(logging.WARNING):
        plugin.bus.send(p.msg)
        # The plugin counts the frame invalid before it logs the warning.
        wait_until(lambda: "Received a vote for QVOTE6" in caplog.text)
        assert "Received a vote for QVOTE6 but this fixid does not exist" in caplog.text
    status = plugin.pl.get_status()
    assert status["Received Frames"] == sentframes
    assert status["Ignored Frames"] == 0
    assert status["Invalid Frames"] == invalidframes
    assert status["Sent Frames"] == 0
    assert status["Send Error Count"] == 0


def test_get_status(plugin):
    status = plugin.pl.get_status()
    assert status["CAN Interface"] == plugin.interface
    assert status["CAN Channel"] == plugin.channel


# We don't really have any of these yet
# def test_owned_outputs():
#     pass

# These aren't implemented yet
# def test_node_identification():
#     pass
#
# def test_node_report():
#     pass
#
# def test_parameter_disable_enable():
#     pass
#
# def test_node_id_set():
#     pass


# G39 (fix-gateway#42): the SHIPPED map.yaml sends ALTSEL as CAN-FIX 461
# (0x1CD, Selected Altitude), as owner, carrying the annunciate flag.
@pytest.fixture
def shipped_map_plugin(config_data, database):
    cc, cc_meta = cfg.from_yaml(
        config_data.replace(
            "tests/config/canfix/map.yaml", "src/fixgw/config/canfix/map.yaml"
        ),
        metadata=True,
    )
    pl = fixgw.plugins.canfix.Plugin("canfix", cc, cc_meta)
    pl.start()
    bus = can.Bus(cc["channel"], interface=cc["interface"])
    wait_until(pl.is_running)
    yield pl, bus
    pl.stop()
    bus.shutdown()


def _next_frame(bus, canid):
    while True:
        msg = bus.recv(1.0)
        assert msg is not None, f"no frame 0x{canid:X} sent"
        if msg.arbitration_id == canid:
            return canfix.parseMessage(msg)


def test_shipped_map_sends_altsel_as_canfix_selected_altitude(shipped_map_plugin, database):
    pl, bus = shipped_map_plugin
    database.write("ALTSEL", 8500)

    p = _next_frame(bus, 0x1CD)
    assert p.name == "Selected Altitude"
    assert p.value == 8500
    assert p.node == 145                 # sent as owner, a normal data update
    assert p.annunciate is False

    database.write("ALTSEL", -1000)      # DINT: the negative end of the range
    assert _next_frame(bus, 0x1CD).value == -1000


def test_shipped_map_sends_the_altsel_annunciate_flag(shipped_map_plugin, database):
    pl, bus = shipped_map_plugin
    database.write("ALTSEL", 5000)
    _next_frame(bus, 0x1CD)

    database.get_raw_item("ALTSEL").annunciate = True
    p = _next_frame(bus, 0x1CD)
    assert p.value == 5000
    assert p.annunciate is True


# BRF44 (fix-gateway#461): OAT is static air temperature, so the shipped map
# reads it from CAN-FIX 1031 (0x407, Static Air Temperature).  Total Air
# Temperature (1030, 0x406) includes the ram rise, V^2/2cp (1.3 degC at
# 100 kt TAS, 5.3 degC at 200 kt), and has no key; it no longer moves OAT.
def test_shipped_map_reads_oat_from_static_air_temperature(shipped_map_plugin, database):
    pl, bus = shipped_map_plugin

    sat = can.Message(is_extended_id=False, arbitration_id=0x407)
    sat.data = string2data("FF000024FA")  # -15.00 degC
    bus.send(sat)
    wait_until(lambda: pl.recvcount == 1 and database.read("OAT")[0] == -15.0,
               message="Static Air Temperature received as OAT")

    tat = can.Message(is_extended_id=False, arbitration_id=0x406)
    tat.data = string2data("FF00006608")  # 21.50 degC
    bus.send(tat)
    wait_until(lambda: pl.recvcount == 2, message="Total Air Temperature received")
    assert database.read("OAT")[0] == -15.0
