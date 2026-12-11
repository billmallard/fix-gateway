"""fixgw.lanserver: the allow-list, capped server and page links the network
plugins share (WEB1, AER-7732). The servers themselves are exercised through
fpl_exchange's and aircraft_page's HTTP tests."""

import logging

from fixgw import lanserver

LOG = logging.getLogger("test.lanserver")


class FakeServer:
    def __init__(self, port):
        self.server_address = ("0.0.0.0", port)


def test_an_unparseable_entry_names_the_option_and_opens_nothing(caplog):
    with caplog.at_level(logging.ERROR):
        assert lanserver.parse_allow(["10.0.0.0/8", "wifi"], LOG, "discovery_allow", "accepting nobody") == []
    assert "discovery_allow: 'wifi' is not an IPv4 network; accepting nobody" in caplog.text
    assert not lanserver.allowed([], "10.1.2.3")
    assert lanserver.allowed(None, "10.1.2.3")
    assert not lanserver.allowed(lanserver.parse_allow("10.0.0.0/8", LOG), "not an address")


def test_links_name_every_other_page_at_the_address_the_client_used():
    lanserver.register("b_page", "Page B", FakeServer(8001))
    lanserver.register("a_page", "Page A", FakeServer(8000))
    try:
        assert lanserver.links("a_page", "192.168.10.1") == [("Page B", "http://192.168.10.1:8001/")]
        assert [t for t, _ in lanserver.links("c_page", "10.0.0.1")] == ["Page A", "Page B"]
    finally:
        lanserver.unregister("a_page")
        lanserver.unregister("b_page")
    assert lanserver.links("c_page", "10.0.0.1") == []
