#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The position slots every position source writes, declared once (SRC5a,
#  fix-gateway#313).

"""Position source slots (MAOS-DESIGN roadmap 9.1, "Source selection for
position", ruled 2026-12-23; doc/position_source.md).

Each position source writes its own numbered slot, ``GPS1*`` to ``GPS3*``,
and compute's position select copies one whole slot into the canonical keys
(``LAT LONG TALT GS TRACK`` and the ``GPS_*`` qualifiers), so a fix's
position, height, speed, track and quality always come from one receiver.
A slot key is the canonical key with its ``GPS_`` prefix dropped and
``GPS<n>`` put in front: ``LAT`` is ``GPS1LAT``, ``GPS_FIX_TYPE`` is
``GPS1FIX_TYPE``.

A plugin's config names its slot (``position_slot``, 1 to 3). Two sources on
one slot would be two writers of every key in it, so the first source to
start takes the slot for the process (``claim_slot``) and any other writes
no position, with a log line naming the holder.

A plugin writes each slot key by name, ``"GPS%dLAT" % slot``, so the writer
register's scan sees it (tools/check_key_writers.py).
"""

from fixgw.autopilot import claim, release

SLOTS = 3

# The canonical keys of the group, in database/position.yaml's order.
GROUP = ("LAT", "LONG", "TALT", "GS", "TRACK",
         "GPS_FIX_TYPE", "GPS_ACCURACY_HORIZ", "GPS_ACCURACY_VERTICAL",
         "GPS_ACCURACY_SPEED", "GPS_SATS_VISIBLE", "GPS_SATS_TRACKED",
         "GPS_ELLIPSOID_ALT", "GPS_PROTECTION_HORIZ", "GPS_PROTECTION_VERT")

# The selector and the select's report (database/position.yaml).
SELECTOR = "POSSRC"
USED = "POSUSED"


def slot_key(n, key):
    """The slot ``n`` key for canonical ``key``: ``GPS2LAT``, ``GPS2FIX_TYPE``."""
    return "GPS%d%s" % (n, key[4:] if key.startswith("GPS_") else key)


def slot_keys(n):
    """canonical key -> slot ``n`` key, for the whole group."""
    return {key: slot_key(n, key) for key in GROUP}


def parse_slot(config, default=1):
    """The ``position_slot`` a plugin's config names, 1 to SLOTS. Anything else
    is a config error, raised as ValueError naming the value."""
    value = config.get("position_slot", default)
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= SLOTS:
        raise ValueError("position_slot must be 1 to %d, not %r" % (SLOTS, value))
    return value


def _group(n):
    return "position slot %d" % n


def claim_slot(n, name, holder):
    """Take slot ``n`` for ``holder``, the plugin named ``name``. Returns None
    when it is taken, or the name of the plugin that already holds it."""
    return claim(_group(n), name, holder)


def release_slot(n, holder):
    """Give slot ``n`` up, if ``holder`` has it."""
    release(_group(n), holder)


def missing_keys(parent, keys):
    """The ``keys`` the database does not define, in order."""
    missing = []
    for key in keys:
        try:
            parent.db_get_item(key)
        except KeyError:
            missing.append(key)
    return missing


def open_slot(parent, name, n, holder=None):
    """Check slot ``n``'s keys and take it for ``holder`` (default ``parent``).
    None when the plugin may write the slot; otherwise the reason it may not,
    naming the missing keys or the holder, for the plugin to log."""
    missing = missing_keys(parent, slot_keys(n).values())
    if missing:
        return ("%s: no position written: the database has no %s "
                "(add database/position.yaml, SRC5a)" % (name, ", ".join(missing)))
    held = claim_slot(n, name, parent if holder is None else holder)
    if held is not None:
        return ("%s: no position written: position slot %d is already %s's; "
                "give this plugin another position_slot (1 to %d)" % (name, n, held, SLOTS))
    return None


def canonical_to_slot(key, n):
    """A key map's canonical group key, redirected to slot ``n``; any other key
    unchanged. For a sim key map an installation edited before the slots
    existed: its ``LAT`` row writes ``GPS1LAT``."""
    return slot_key(n, key) if key in GROUP else key
