#  SPDX-License-Identifier: GPL-2.0-or-later
"""The glide plugin's pack readers, under their GLIDE3 name.  Since TERR3
(AER-9633) they are ``fixgw.pack_readers``, shared with the terrain alert
engine; this name is that module itself, not a copy, so a reader or a
setting changed through either name is changed for both plugins."""

import sys

from fixgw import pack_readers

sys.modules[__name__] = pack_readers
