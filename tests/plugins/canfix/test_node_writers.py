"""A CAN-FIX input write is attributed to the node that sent it (PROV6, AER-6933).

Every parameter frame carries its sender's node id.  Before this, every frame
landed as the one writer `canfix`, so two nodes sending one parameter overwrote
each other with no second-writer warning.
"""

from unittest.mock import patch

import can
import canfix

from tests.waiting import wait_until


def _send_pitch(plugin, database, node, value):
    p = canfix.Parameter()
    p.identifier = 0x180  # Pitch Angle, PITCH in the test map
    p.index = 0
    p.node = node
    p.value = value
    plugin.bus.send(p.msg)
    wait_until(lambda: database.read("PITCH")[0] == value)


def test_two_nodes_on_one_parameter_raise_the_second_writer_warning(plugin, database):
    """FIXGW-CANFIX-003 | FIXGW-DB-011 | Two nodes on one parameter raise the second writer warning."""
    with patch.object(database, "log") as log:
        _send_pitch(plugin, database, 0x81, 1.0)
        _send_pitch(plugin, database, 0x81, 2.0)
        log.warning.assert_not_called()
        _send_pitch(plugin, database, 0x82, 3.0)
    assert database.read("PITCH")[0] == 3.0
    log.warning.assert_called_once()
    msg = log.warning.call_args.args[0]
    assert "PITCH" in msg and "canfix:0x81" in msg and "canfix:0x82" in msg
    assert database.get_raw_item("PITCH").writers == ["canfix:0x81", "canfix:0x82"]


def test_one_node_writing_raises_nothing(plugin, database):
    """FIXGW-CANFIX-003 | One node writing raises nothing."""
    with patch.object(database, "log") as log:
        for v in (1.0, 2.0, 3.0):
            _send_pitch(plugin, database, 0x81, v)
    assert database.read("PITCH")[0] == 3.0
    log.warning.assert_not_called()
    assert database.get_raw_item("PITCH").writers == ["canfix:0x81"]


def test_a_node_specific_frame_names_its_node(plugin, database):
    # A node-specific frame is rewritten as a parameter from the sending node
    # (plugins/canfix/__init__.py), so its write names that node too.
    """FIXGW-CANFIX-003 | A node specific frame names its node."""
    msg = can.Message(arbitration_id=0x6E0 + 0x91, is_extended_id=False)
    msg.data = bytearray([12, 0x90, 0x01, 0x0C, 0x7B])  # BARO 31.50
    plugin.bus.send(msg)
    wait_until(lambda: database.read("BARO")[0] == 31.50)
    assert database.read("BARO")[0] == 31.50
    assert database.get_raw_item("BARO").writers == ["canfix:0x91"]
