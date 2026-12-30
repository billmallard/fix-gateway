"""dynon writes the D10/D100 heading field into HEAD (BRF43, fix-gateway#460).

It wrote the 0-359 heading into YAW, a -180..180 key, so every heading past
180 read 180 and HEAD, which the HSI reads, was never written. This runs
against the shipped database, whose YAW range is what clamped it.
"""

from unittest.mock import MagicMock

from fixgw.plugins.dynon import Plugin
from .test_dynon import _build_msg


def test_heading_goes_to_head_on_the_shipped_database(database):
    """FIXGW-DYNON-003 | Heading goes to head on the shipped database."""
    plugin = Plugin("dynon-test", {"port": "/dev/null"}, {})
    plugin.log = MagicMock()
    yaw_before = database.read("YAW")[0]
    for heading in (90, 270, 359):
        plugin._parse(_build_msg(yaw=heading))
        assert database.read("HEAD")[0] == heading
    assert database.read("YAW")[0] == yaw_before
