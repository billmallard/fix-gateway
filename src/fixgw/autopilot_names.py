#  SPDX-License-Identifier: GPL-2.0-or-later
#
#  The names the autopilot keys carry (doc/autopilot_keys.md, AFC1), declared
#  once (ENUM1, AER-6953).
#
#  APLAT holds one of LATERAL_MODES and APLATARM a comma list of them; APVERT
#  and APVERTARM the same from VERTICAL_MODES. APCMD and APCAPS carry
#  REQUESTS. Every autopilot source writes from these, and its tests check
#  that it does. pyEfis's control head lights a key from these names, and
#  pyEfis's tests/instruments/autopilot/test_mode_enums.py, run from this
#  repo's CI, reads this file as source: a name added here goes red until
#  the head lights a key for it or declares that it lights none. So keep
#  each a plain tuple of string literals.

# The modes the source is flying, not the buttons: NAV is a request, and
# produces GPS, VOR, LOC or BC. ROL and PIT hold the attitude the autopilot
# was given, with no mode selected.
LATERAL_MODES = ("ROL", "HDG", "TRK", "GPS", "VOR", "LOC", "BC", "LVL", "RNP")
VERTICAL_MODES = ("PIT", "ALT", "VS", "IAS", "VNAV", "GS", "GP", "LVL")

# The requests a head may write to APCMD, and an adapter list on APCAPS.
REQUESTS = ("AP", "FD", "YD", "LVL", "HDG", "TRK", "NAV", "APR", "IAS",
            "VNAV", "VS", "ALT", "DISC")
