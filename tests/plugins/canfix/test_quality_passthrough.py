"""A CAN-FIX parameter's own quality and failure flags reach the FIX key it maps to.

A CAN-FIX sender says a value is suspect (the quality bit) or that it has failed (the
failure bit) in the parameter frame itself. The gateway's only part in it is to carry
those flags onto the key with the value, so the display shows the sender's verdict.
"""

import canfix

from tests.waiting import wait_until


def _send_pitch(plugin, value, quality=False, failure=False, annunciate=False):
    p = canfix.Parameter()
    p.identifier = 0x180  # Pitch Angle, PITCH in the test map
    p.index = 0
    p.node = 0x81
    p.value = value
    p.quality = quality
    p.failure = failure
    p.annunciate = annunciate
    plugin.bus.send(p.msg)


def _flags(database):
    value, annunciate, _old, bad, fail, _secfail = database.read("PITCH")
    return value, annunciate, bad, fail


def test_the_senders_quality_bit_makes_the_key_bad(plugin, database):
    """FIXGW-CANFIX-001 | A frame whose quality bit is set writes its value with the key
    flagged bad; the next frame with the bit clear clears it."""
    _send_pitch(plugin, 4.0, quality=True)
    wait_until(lambda: _flags(database) == (4.0, False, True, False))
    _send_pitch(plugin, 5.0)
    wait_until(lambda: _flags(database) == (5.0, False, False, False))


def test_the_senders_failure_bit_makes_the_key_failed(plugin, database):
    """FIXGW-CANFIX-001 | A frame whose failure bit is set writes the key failed; the
    next frame with the bit clear clears it."""
    _send_pitch(plugin, -3.0, failure=True)
    wait_until(lambda: _flags(database) == (-3.0, False, False, True))
    _send_pitch(plugin, -2.0)
    wait_until(lambda: _flags(database) == (-2.0, False, False, False))


def test_the_senders_annunciate_bit_reaches_the_key(plugin, database):
    """FIXGW-CANFIX-001 | The annunciate bit is carried onto the key with the value."""
    _send_pitch(plugin, 1.0, annunciate=True)
    wait_until(lambda: _flags(database) == (1.0, True, False, False))
    _send_pitch(plugin, 1.5)
    wait_until(lambda: _flags(database) == (1.5, False, False, False))
