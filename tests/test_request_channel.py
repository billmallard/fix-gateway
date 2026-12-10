"""fixgw.request_channel: one call per value write, none for a flag change
(CMDREPLAY1, AER-7728).  On the real database, whose flag setters fire the
callbacks as Net-FIX's flag sentence does."""

import fixgw.plugin as plugin_base
from fixgw.request_channel import RequestChannel


def listen(database, key):
    got = []
    channel = RequestChannel(plugin_base.PluginBase("test", {}, {}))
    channel.listen(key, got.append)
    return channel, got


def test_a_write_is_one_call_with_the_bare_value(database):
    _channel, got = listen(database, "COMCMD1")
    database.write("COMCMD1", "1 SWAP")
    assert got == ["1 SWAP"]


def test_a_flag_change_is_no_call(database):
    _channel, got = listen(database, "COMCMD1")
    database.write("COMCMD1", "1 SWAP")
    item = database.get_raw_item("COMCMD1")
    for flag in ("bad", "old", "fail", "secfail", "annunciate"):
        setattr(item, flag, True)
        setattr(item, flag, False)
    assert got == ["1 SWAP"]


def test_a_flag_change_before_any_write_is_no_call(database):
    # A frequency request at 0 means "tune nothing" to sdr_vor: a flag
    # change on the key's initial value must not clear the radio.
    _channel, got = listen(database, "NAV2STDFREQSET")
    item = database.get_raw_item("NAV2STDFREQSET")
    item.bad = True
    item.bad = False
    assert got == []


def test_the_same_value_written_twice_is_two_calls(database):
    _channel, got = listen(database, "COMSTDFREQSET1")
    database.write("COMSTDFREQSET1", 119100)
    database.write("COMSTDFREQSET1", 119100)
    assert got == [119100, 119100]


def test_close_removes_the_callbacks(database):
    channel, got = listen(database, "COMCMD1")
    channel.close()
    database.write("COMCMD1", "1 SWAP")
    assert got == []
    assert channel.callbacks == []
