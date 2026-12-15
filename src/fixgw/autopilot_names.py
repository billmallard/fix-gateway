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
#  each a plain tuple of string literals. Which state lights which key is
#  declared below them, under "the lamps".

# The modes the source is flying, not the buttons: NAV is a request, and
# produces GPS, VOR, LOC or BC. ROL and PIT hold the attitude the autopilot
# was given, with no mode selected.
LATERAL_MODES = ("ROL", "HDG", "TRK", "GPS", "VOR", "LOC", "BC", "LVL")
VERTICAL_MODES = ("PIT", "ALT", "VS", "IAS", "VNAV", "GS", "GP", "LVL")

# The requests a head may write to APCMD, and an adapter list on APCAPS.
REQUESTS = ("AP", "FD", "YD", "LVL", "HDG", "TRK", "NAV", "APR", "IAS",
            "VNAV", "VS", "ALT", "DISC")

# Why the latched disconnect alert happened, on APDISCSRC ("" when none is
# latched): the pilot's own disconnect, which clears itself, or anything else,
# which waits for an acknowledgement (APDISC1, AER-8181).
DISC_SOURCES = ("PILOT", "AUTO")

# -- the lamps (BRF45, AER-7831) ------------------------------------------------
#
# Which reported state lights which head key, declared once. Tessera's
# autopilot page lights from lamp_state; pyEfis's control head has its own
# reported_state, and its tests/instruments/autopilot/test_mode_enums.py, run
# from this repo's CI and from pyEfis's, runs this file's lamp_state beside
# it on every declared name: a row changed here, or a rule changed there,
# goes red until the other side agrees. So this file imports nothing, and the
# tables stay plain literals.

OFF = "off"
ARMED = "armed"
ACTIVE = "active"

# A key lit by an engage flag: ACTIVE while the flag is set, never armed.
ENGAGED_BY = {"AP": "APENG", "FD": "FDENG", "YD": "YDENG"}
# The reported modes that light a key: ACTIVE while APLAT (APVERT) is one of
# them, ARMED while APLATARM (APVERTARM) lists one. NAV produces GPS, VOR, LOC
# or BC; APR the vertical approach guidance, GS or GP.
LATERAL_LAMPS = {
    "HDG": ("HDG",),
    "TRK": ("TRK",),
    "NAV": ("GPS", "VOR", "LOC", "BC"),
    "LVL": ("LVL",),
}
VERTICAL_LAMPS = {
    "APR": ("GS", "GP"),
    "ALT": ("ALT",),
    "VS": ("VS",),
    "IAS": ("IAS",),
    "VNAV": ("VNAV",),
    "LVL": ("LVL",),
}
# Keys never shown armed, whatever an armed list holds.
NEVER_ARMED = ("LVL",)
# A flag that shows a key armed when the modes leave it off: capturing the
# selected altitude, ALT is on its way.
ARMED_BY = {"ALT": "APALTCAP"}


def lamp_state(key, state):
    """OFF, ARMED or ACTIVE for head key `key` from the reported state alone:
    `state` maps APENG, FDENG, YDENG and APALTCAP to bools, APLAT and APVERT
    to a name, APLATARM and APVERTARM to a tuple of names. A press has no
    input here: the head asks, the autopilot decides."""
    if key in ENGAGED_BY:
        return ACTIVE if state[ENGAGED_BY[key]] else OFF
    lat = LATERAL_LAMPS.get(key, ())
    vert = VERTICAL_LAMPS.get(key, ())
    if state["APLAT"] in lat or state["APVERT"] in vert:
        return ACTIVE
    if key not in NEVER_ARMED and (
            any(n in lat for n in state["APLATARM"])
            or any(n in vert for n in state["APVERTARM"])):
        return ARMED
    if key in ARMED_BY and state[ARMED_BY[key]]:
        return ARMED
    return OFF
