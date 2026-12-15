"""A plugin's state file, written whole or not at all (FUELC3, AER-8045).

A plugin that carries state across a restart keeps it in one small JSON
file.  The file is written to a temporary file in the same directory and
then moved over the old one with ``os.replace``, so a power cut mid-write
leaves the previous file, never half of the new one.  The temporary name is
unique to each write, so two threads writing the same state file cannot
take each other's temporary file (fix-gateway#169 was that race on a shared
``.tmp`` name).  Which of two writers lands last is still the caller's to
order.

``state_persist``, ``flightplan`` and ``audio`` each carry their own copy of
this pattern.  Moving them onto this module is the Architecture register's
row, not FUELC3's (doc/fuel_computer.md section 10).
"""

import json
import os
import tempfile


def write(path, data):
    """Write ``data`` to ``path`` as JSON, atomically.  Raises OSError (or
    TypeError for data JSON cannot hold); the old file is then untouched."""
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", suffix=".tmp",
                               dir=directory)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read(path):
    """The data in ``path``, or None when there is no file.  Raises
    ValueError for a file that is not JSON, and OSError when it cannot be
    read: the caller says what an unreadable state means."""
    try:
        with open(path, "r") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
