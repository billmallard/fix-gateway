#  Copyright (c) 2019 Phil Birkelbach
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

import io
import time
import yaml
import socket
import logging

import pytest

import fixgw.plugins.netfix
from fixgw import cfg
from tests.waiting import wait_until


def _counts(pl):
    """(Messages Received, Messages Sent) on the first connection, or None.

    The receive thread counts a frame after handling it and the send thread
    counts a reply after sending it, so a reply can reach the client before
    either count moves."""
    conn = pl.get_status().get("Connection 0")
    if conn is None:
        return None
    return conn["Messages Received"], conn["Messages Sent"]


def _received(pl):
    """Frames the receive thread has handled on the first connection, or None."""
    counts = _counts(pl)
    return counts and counts[0]


def test_value_write(plugin,database):
    plugin.sock.sendall("@wALT;2500\n".encode())
    res = plugin.sock.recv(1024).decode()
    wait_until(lambda: _counts(plugin.pl) == (1, 1))
    assert res == "@wALT;2500.0;00000\n"
    x = database.read("ALT")
    assert x == (2500.0, False, False, False, False, False)
    status = plugin.pl.get_status()
    assert status['Current Connections'] == 1
    assert status['Connection 0']['Client'][0] == '127.0.0.1'
    assert status['Connection 0']['Messages Received'] == 1
    assert status['Connection 0']['Messages Sent'] == 1


def test_subscription(plugin,database):
    """FIXGW-NET-001 | Subscription."""
    plugin.sock.sendall("@sALT\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@sALT\n"
    database.write("ALT", 3000)
    res = plugin.sock.recv(1024).decode()
    assert res == "ALT;3000.0;00000\n"
    wait_until(lambda: _counts(plugin.pl) == (1, 2))
    status = plugin.pl.get_status()
    assert status['Current Connections'] == 1
    assert status['Connection 0']['Client'][0] == '127.0.0.1'
    assert status['Connection 0']['Messages Received'] == 1
    assert status['Connection 0']['Messages Sent'] == 2
    assert status['Connection 0']['Subscriptions'] == 1

def test_multiple_subscription_fail(plugin,database):
    """Subscribing to the same point a second time returns an error"""
    plugin.sock.sendall("@sALT\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@sALT\n"

    database.write("ALT", 3100)
    res = plugin.sock.recv(1024).decode()
    assert res == "ALT;3100.0;00000\n"

    plugin.sock.sendall("@sALT\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@sALT!002\n"

def test_subscription_invalid_fixid(plugin):
    plugin.sock.sendall("@sNOPE\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@sNOPE!001\n"

def test_unsubscribe_invalid_fixid(plugin):
    plugin.sock.sendall("@uNOPE\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@uNOPE!001\n"

def test_unsubscribe(plugin,database):
    plugin.sock.sendall("@sIAS\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@sIAS\n"
    plugin.sock.sendall("@sALT\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@sALT\n"

    database.write("IAS", 120.0)
    database.write("ALT", 3100)
    res = plugin.sock.recv(1024).decode()
    assert res == "IAS;120.0;00000\nALT;3100.0;00000\n"

    plugin.sock.sendall("@uIAS\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@uIAS\n"

    database.write("IAS", 125.0)
    database.write("ALT", 3200)
    res = plugin.sock.recv(1024).decode()
    assert res == "ALT;3200.0;00000\n"

def test_normal_write(plugin,database):
    """FIXGW-NET-003 | Normal write."""
    plugin.sock.sendall("IAS;121.2;0000\n".encode())
    wait_until(lambda: database.read("IAS")[0] == 121.2)
    x = database.read("IAS")
    assert x == (121.2, False, False, False, False, False)

    plugin.sock.sendall("IAS;121.3;1000\n".encode())
    wait_until(lambda: database.read("IAS")[0] == 121.3)
    x = database.read("IAS")
    assert x == (121.3, True, False, False, False, False)

    plugin.sock.sendall("IAS;121.4;0100\n".encode())
    wait_until(lambda: database.read("IAS")[0] == 121.4)
    x = database.read("IAS")
    assert x == (121.4, False, False, True, False, False)

    plugin.sock.sendall("IAS;121.5;0010\n".encode())
    wait_until(lambda: database.read("IAS")[0] == 121.5)
    x = database.read("IAS")
    assert x == (121.5, False, False, False, True, False)

    plugin.sock.sendall("IAS;121.6;0001\n".encode())
    wait_until(lambda: database.read("IAS")[0] == 121.6)
    x = database.read("IAS")
    assert x == (121.6, False, False, False, False, True)


def _set_client_flags(database, key):
    item = database.get_raw_item(key)
    item.annunciate = True
    item.bad = True
    item.fail = True
    item.secfail = True


@pytest.mark.parametrize("sentence", ["IAS;122.4\n", "IAS;122.4;\n"])
def test_short_sentence_writes_with_flags_cleared(plugin, database, sentence):
    """FIXGW-NET-003 | Omitted flags are assumed 0, as the spec says. A sentence with no
    flags used to raise an IndexError, logged at debug, and write nothing
    (fix-gateway #128)."""
    _set_client_flags(database, "IAS")
    plugin.sock.sendall(sentence.encode())
    wait_until(lambda: database.read("IAS")[0] == 122.4)
    assert database.read("IAS") == (122.4, False, False, False, False, False)


@pytest.mark.parametrize(
    "flags, expected",
    [
        ("1", (True, False, False, False)),
        ("01", (False, True, False, False)),
        ("011", (False, True, True, False)),
    ],
)
def test_partial_flags_default_the_rest_to_zero(plugin, database, flags, expected):
    """FIXGW-NET-003 | Partial flags default the rest to zero."""
    _set_client_flags(database, "IAS")
    plugin.sock.sendall("IAS;122.5;{}\n".format(flags).encode())
    wait_until(lambda: database.read("IAS")[0] == 122.5)
    a, b, f, s = expected
    assert database.read("IAS") == (122.5, a, False, b, f, s)


def test_bool_wire_format_is_python_true_false(plugin, database):
    """Booleans go out as True/False; on the way in, true/yes/1 in any case
    is true and anything else is false -- including the old spec's T."""
    for i, (sent, stored) in enumerate([("True", True), ("False", False), ("yes", True),
                                        ("1", True), ("0", False), ("T", False)]):
        plugin.sock.sendall("BTN1;{};0000\n".format(sent).encode())
        # Two frames per pass (this write and the @r below): wait until the
        # receive thread has handled this one; the value may not change.
        wait_until(lambda: _received(plugin.pl) == 2 * i + 1)
        assert database.read("BTN1")[0] is stored, sent
        plugin.sock.sendall("@rBTN1\n".encode())
        res = plugin.sock.recv(1024).decode()
        assert res == "@rBTN1;{};00000\n".format(stored)


def test_string_wire_format_has_no_prefix(plugin, database):
    """A string is sent bare. Nothing adds or strips a leading '&', so one a
    client sends is stored as part of the value."""
    plugin.sock.sendall("ACID;N123AB;0000\n".encode())
    wait_until(lambda: _received(plugin.pl) == 1)
    assert database.read("ACID")[0] == "N123AB"
    plugin.sock.sendall("ACID;&N123AB;0000\n".encode())
    wait_until(lambda: _received(plugin.pl) == 2)
    assert database.read("ACID")[0] == "&N123AB"
    plugin.sock.sendall("@rACID\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rACID;&N123AB;00000\n"

def test_read(plugin,database):
    """FIXGW-NET-002 | Read."""
    database.write("IAS", 105.4)
    plugin.sock.sendall("@rIAS\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rIAS;105.4;00000\n"

    i = database.get_raw_item("IAS")
    i.annunciate = True
    plugin.sock.sendall("@rIAS\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rIAS;105.4;10000\n"

    i.bad = True
    plugin.sock.sendall("@rIAS\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rIAS;105.4;10100\n"

    i.fail = True
    plugin.sock.sendall("@rIAS\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rIAS;105.4;10110\n"

    i.secfail = True
    plugin.sock.sendall("@rIAS\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rIAS;105.4;10111\n"


    i.annunciate = False
    plugin.sock.sendall("@rIAS\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rIAS;105.4;00111\n"

    i.bad = False
    plugin.sock.sendall("@rIAS\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rIAS;105.4;00011\n"

    i.fail = False
    plugin.sock.sendall("@rIAS\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rIAS;105.4;00001\n"

    i.secfail = False
    plugin.sock.sendall("@rIAS\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rIAS;105.4;00000\n"


def test_read_errors(plugin,database):
    """FIXGW-NET-002 | Read errors."""
    plugin.sock.sendall("@rJUNKID\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rJUNKID!001\n"

    # Try it with a good key but bad aux
    plugin.sock.sendall("@rOILP1.lowWarned\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rOILP1.lowWarned!001\n"


def test_write_errors(plugin,database):
    plugin.sock.sendall("@wJUNKID;12.8\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@wJUNKID!001\n"

    # Try a gibberish value
    plugin.sock.sendall("@wOILP1;43XXX\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@wOILP1!003\n"

    # Try with non existent value
    plugin.sock.sendall("@wOILP1\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@wOILP1!003\n"

    # Try with almost non existent value
    plugin.sock.sendall("@wOILP1;\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@wOILP1!003\n"

    # Try it with a good key but bad aux
    plugin.sock.sendall("@wOILP1.lowWarned;12.0\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@wOILP1.lowWarned!001\n"


def test_value_write_with_subscription(plugin,database):
    """FIXGW-NET-001 | A value write on a subscribed point gets no response"""
    plugin.sock.sendall("@sALT\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@sALT\n"

    plugin.sock.sendall("@sIAS\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@sIAS\n"

    # writing both from database should give subscription returns
    database.write("IAS", 135.4)
    database.write("ALT", 4300)
    res = plugin.sock.recv(1024).decode()
    assert res == "IAS;135.4;00000\nALT;4300.0;00000\n"

    # writing over the socket should not create a callback
    plugin.sock.sendall("@wALT;3200\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@wALT;3200.0;00000\n"

    database.write("IAS", 132.4)
    res = plugin.sock.recv(1024).decode()
    # we should only get the IAS one
    assert res == "IAS;132.4;00000\n"

    # using a normal write should do the same
    plugin.sock.sendall("ALT;3400;000\n".encode())
    database.write("IAS", 136.4)
    res = plugin.sock.recv(1024).decode()
    assert res == "IAS;136.4;00000\n"


def test_aux_write(plugin,database):
    plugin.sock.sendall("@wOILP1.lowWarn;12.5\n".encode())
    plugin.sock.recv(1024).decode()
    x = database.read("OILP1.lowWarn")
    assert x == 12.5


def test_aux_subscription(plugin,database):
    plugin.sock.sendall("@sOILP1\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@sOILP1\n"

    database.write("OILP1.lowWarn", 12.5)
    res = plugin.sock.recv(1024).decode()
    assert res == "OILP1.lowWarn;12.5\n"


def test_string_type(plugin):
    plugin.sock.sendall("@wACID;727WB\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@wACID;727WB;00000\n"


def test_none_string(plugin,database):
    database.write("ACID", None)
    plugin.sock.sendall("@rACID\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rACID;;00000\n"


def test_list(plugin,database):
    # Get out list from the database and sort it
    db = database.listkeys()
    db.sort()
    # get list from the server, convert to list and sort
    plugin.sock.sendall("@l\n".encode())
    rdb = []
    # Need to loop over multiple responses
    # This is a hack, we should actually verify the headers
    # since they would also inform us
    # when to stop reading
    done = False
    data = ""
    while not done:
        try:
            data = data + plugin.sock.recv(1024).decode()
        except:
            done = True
    lines = data.split("\n")
    for line in lines:
        if len(line) > 4:
            a = line.split(";")
            rdb = rdb + a[2].split(",")

    rdb.sort()
    # join them back into a string and compare.  This is mostly
    # just to make it easy to see if it fails
    assert ",".join(db) == ",".join(rdb)

def test_tol_subscription(plugin):
    """FIXGW-NET-001 | FIXGW-DB-003 | Tol subscription."""
    start = time.time()
    plugin.sock.sendall("@sROLL\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@sROLL\n"

    plugin.sock.sendall("@wROLL;0.5\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@wROLL;0.5;00000\n"

    # Behaviour under test: the 200 ms TOL lapses.  The database marks the key
    # old on its next 1 s update tick, so the update can come up to 1.2 s after
    # the write: longer than the fixture's 1.0 s socket timeout.
    plugin.sock.settimeout(3.0)
    res = plugin.sock.recv(1024).decode()
    plugin.sock.settimeout(1.0)
    assert res == "ROLL;0.5;01000\n"

    elapsed = time.time() - start
    assert elapsed > 0.2

def test_get_report(plugin,database):
    plugin.sock.sendall("@qAOA\n".encode())
    res = plugin.sock.recv(1024).decode()
    i = database.get_raw_item("AOA")
    s = "@qAOA;{};{};{};{};{};{};{}\n".format(
        i.description,
        i.typestring,
        i.min,
        i.max,
        i.units,
        i.tol,
        ",".join(i.aux.keys()),
    )
    assert res == s

def test_min_max(plugin,database):
    i = database.get_raw_item("ALT")
    val = str(i.min - 100)
    plugin.sock.sendall("@wALT;{}\n".format(val).encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@wALT;{};00000\n".format(i.min)

    i = database.get_raw_item("ALT")
    val = str(i.max + 100)
    plugin.sock.sendall("@wALT;{}\n".format(val).encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@wALT;{};00000\n".format(i.max)


def test_flags(plugin):
    plugin.sock.sendall("@fALT;a;1\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@fALT;a;1\n"

    plugin.sock.sendall("@rALT\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rALT;0.0;10000\n"

    plugin.sock.sendall("@fALT;a;0\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@fALT;a;0\n"

    plugin.sock.sendall("@rALT\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res ==  "@rALT;0.0;00000\n"


    plugin.sock.sendall("@fALT;b;1\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@fALT;b;1\n"

    plugin.sock.sendall("@rALT\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rALT;0.0;00100\n"

    plugin.sock.sendall("@fALT;b;0\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@fALT;b;0\n"

    plugin.sock.sendall("@rALT\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rALT;0.0;00000\n"


    plugin.sock.sendall("@fALT;f;1\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@fALT;f;1\n"

    plugin.sock.sendall("@rALT\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rALT;0.0;00010\n"

    plugin.sock.sendall("@fALT;f;0\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@fALT;f;0\n"

    plugin.sock.sendall("@rALT\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rALT;0.0;00000\n"


    plugin.sock.sendall("@fALT;s;1\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@fALT;s;1\n"

    plugin.sock.sendall("@rALT\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rALT;0.0;00001\n"

    plugin.sock.sendall("@fALT;s;0\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@fALT;s;0\n"

    plugin.sock.sendall("@rALT\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@rALT;0.0;00000\n"

    plugin.sock.sendall("@fALT;o;0\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@fALT;o;0\n"

def test_subscribe_flags(plugin,database):
    """FIXGW-NET-001 | Test that writing just the flags will trigger a subscription response"""
    plugin.sock.sendall("@sALT\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@sALT\n"

    i = database.get_raw_item("ALT")
    i.annunciate = True
    res = plugin.sock.recv(1024).decode()
    assert res == "ALT;0.0;10000\n"

    i.annunciate = False
    res = plugin.sock.recv(1024).decode()
    assert res == "ALT;0.0;00000\n"

    i.bad = True
    res = plugin.sock.recv(1024).decode()
    assert res == "ALT;0.0;00100\n"

    i.bad = False
    res = plugin.sock.recv(1024).decode()
    assert res == "ALT;0.0;00000\n"

    i.fail = True
    res = plugin.sock.recv(1024).decode()
    assert res == "ALT;0.0;00010\n"

    i.fail = False
    res = plugin.sock.recv(1024).decode()
    assert res == "ALT;0.0;00000\n"

    i.secfail = True
    res = plugin.sock.recv(1024).decode()
    assert res == "ALT;0.0;00001\n"

    i.secfail = False
    res = plugin.sock.recv(1024).decode()
    assert res == "ALT;0.0;00000\n"


def test_unknown_command(plugin):
    """FIXGW-NET-004 | Unknown command."""
    plugin.sock.sendall("@oALT\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@oALT!004\n"


def test_empty_and_bare_at_frames_keep_connection_alive(plugin, database):
    """FIXGW-NET-004 | An empty line and a bare '@' used to raise IndexError in the
    connection thread, leaving the client deaf (#67)."""
    database.write("IAS", 105.4)
    plugin.sock.sendall("\n\n@\n@rIAS\n".encode())
    res = ""
    while res.count("\n") < 2:
        chunk = plugin.sock.recv(1024).decode()
        if not chunk:  # Server closed the connection
            break
        res += chunk
    assert res == "@!004\n@rIAS;105.4;00000\n"


def test_status_command(plugin):
    plugin.sock.sendall("@xstatus\n".encode())
    res = plugin.sock.recv(1024).decode()
    # This should be improved
    # Not sure how to init the status so we get actual data
    assert '@xstatus;' in res

def test_kill_command(plugin):
    plugin.sock.sendall("@xkill\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == '@xkill\n'

def test_bad_command(plugin):
    plugin.sock.sendall("@xbad\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == '@xbad!001\n'

def test_set_flag_for_bad_id(plugin):
    plugin.sock.sendall("@fNOPE;a;1\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == '@fN!001\n'

def test_flag_with_invalid_flag(plugin):
    plugin.sock.sendall("@fALT;n;1\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@fA!002\n"

def test_flag_with_invalid_setting(plugin):
    plugin.sock.sendall("@fALT;a;2\n".encode())
    res = plugin.sock.recv(1024).decode()
    assert res == "@fA!003\n"

    # def test_decimal_places(self):
    #     pass

def test_read_non_tuple_fixid(plugin,database):
    database.write("IAS.Min", "20.5")
    plugin.sock.sendall("@rIAS.Min\n".encode())
    res = plugin.sock.recv(1024).decode()
    a = res.split(';')
    assert a[1] == "20.5\n"

def test_send_invalid_value_update(plugin, database, caplog):
    """FIXGW-NET-004 | A frame that is neither ID;value nor ID;value;flags is logged and
    nothing is written. (`IAS;10` used to be the example here: it is now a
    valid write with its flags omitted, fix-gateway #128.)"""
    with caplog.at_level(logging.DEBUG):
        plugin.sock.sendall("IAS\n".encode())
        # The frame has been handled (and nothing written) once it is counted.
        wait_until(lambda: _received(plugin.pl) == 1)
        assert 'Bad Frame IAS from 127.0.0.1' in caplog.text
        assert database.read("IAS")[0] == 0.0

def test_send_invalid_value_update2(plugin, database, caplog):
    """FIXGW-NET-004 | Send invalid value update2."""
    with caplog.at_level(logging.DEBUG):
        plugin.sock.sendall("IAS;10;10;10;10;10\n".encode())
        # The frame has been handled (and nothing written) once it is counted.
        wait_until(lambda: _received(plugin.pl) == 1)
        assert 'Bad Frame IAS;10;10;10;10;10 from 127.0.0.1' in caplog.text
        assert database.read("IAS")[0] == 0.0




def test_subscriber_gets_old_flag_when_another_reader_sees_expiry_first(plugin, database):
    """FIXGW-NET-001 | FIXGW-DB-003 | AER-4246: a key aging out reaches the subscriber even when some other
    reader (FLIGHTPLAN reading LAT, say) touches it before update() runs"""
    database.get_raw_item("IAS").tol = 100
    plugin.sock.sendall("@sIAS\n".encode())
    assert plugin.sock.recv(1024).decode() == "@sIAS\n"
    database.write("IAS", 120.0)
    assert plugin.sock.recv(1024).decode() == "IAS;120.0;00000\n"

    time.sleep(0.2)  # Behaviour under test: the 100 ms TOL must lapse.
    assert database.read("IAS")[2] is True  # the other reader
    database.update()

    assert plugin.sock.recv(1024).decode() == "IAS;120.0;01000\n"


def test_back_to_back_connections_not_refused(plugin, database, netfix_port):
    """FIXGW-NET-007 | One-shot clients that connect, read and close in quick succession must
    never be refused.  The listening socket used to be re-created after every
    accept(), so a connect that landed in the gap before the next bind() got
    ECONNREFUSED, and one still queued in the old socket's backlog when it
    was closed got ECONNRESET (fix-gateway #43)."""
    database.write("ALT", 2000)
    refused = 0
    for _ in range(100):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(1.0)
        try:
            s.connect(("127.0.0.1", netfix_port))
        except ConnectionRefusedError:
            refused += 1
            continue
        try:
            s.sendall("@rALT\n".encode())
            assert s.recv(1024).decode() == "@rALT;2000.0;00000\n"
        finally:
            s.close()
    assert refused == 0


def test_stop_releases_listening_socket(netfix_config, database, netfix_port, netfix_connect):
    """FIXGW-NET-007 | stop() still ends the server thread on the accept timeout and closes
    the listening socket, so the port stops accepting."""
    nc, nc_meta = cfg.from_yaml(netfix_config, metadata=True)
    pl = fixgw.plugins.netfix.Plugin("netfix", nc, nc_meta)
    pl.start()
    s = netfix_connect(netfix_port)
    s.close()
    pl.stop()
    assert not pl.thread.is_alive()
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(1.0)
    with pytest.raises(ConnectionRefusedError):
        s.connect(("127.0.0.1", netfix_port))
    s.close()


def test_client_that_never_reads_is_dropped(netfix_port, database, caplog):
    """FIXGW-NET-006 | A client that subscribes and then never reads: its send queue stays
    at send_queue_size, the writer is never held up, and the server drops
    the client with a warning and counts it in status (BRF35). Before, the
    queue was unbounded and grew at the bus rate until the client left."""
    nc, nc_meta = cfg.from_yaml(
        f"""
type: server
host: 127.0.0.1
port: {netfix_port}
timeout: 0.2
send_queue_size: 50
""",
        metadata=True,
    )
    pl = fixgw.plugins.netfix.Plugin("netfix", nc, nc_meta)
    pl.start()
    s = None
    try:
        def _connect():
            c = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            # A small window, so the kernel buffers fill and the queue backs up.
            c.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
            try:
                c.connect(("127.0.0.1", netfix_port))
            except ConnectionRefusedError:
                c.close()
                return None
            return c

        s = wait_until(_connect)
        s.sendall("@sTIMEZ\n".encode())
        wait_until(lambda: (_counts(pl) or (0, 0))[0] == 1)
        co = pl.thread.threads[0][0].co

        peak = 0
        with caplog.at_level(logging.WARNING, logger="fixgw.netfix"):
            start = time.monotonic()
            # About 20 MB of updates, well past the socket buffers.
            for i in range(10000):
                database.write("TIMEZ", "{:05d}".format(i) + "x" * 2000)
                peak = max(peak, co.queue.qsize())
            elapsed = time.monotonic() - start

            wait_until(lambda: pl.get_status()["Clients Dropped"] == 1)
            wait_until(lambda: pl.get_status()["Current Connections"] == 0)

        assert peak <= 50
        # Unblocked writes; a writer held on a full queue never finishes.
        assert elapsed < 30
        dropped = [
            r for r in caplog.records
            if r.levelno == logging.WARNING and "Dropping client" in r.getMessage()
        ]
        assert len(dropped) == 1
        assert "send queue is full (50 messages)" in dropped[0].getMessage()
    finally:
        if s is not None:
            s.close()
        pl.stop()
    assert not pl.thread.is_alive()
